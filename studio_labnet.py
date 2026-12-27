"""Turn-scoped HTTPS input for the workspace. The guest supplies only an ID."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
import ipaddress
import os
import re
from urllib.parse import parse_qsl, unquote, urlsplit

import httpx

from studio_research import (
    _AUTH_PARAMS, _INTERNAL, _NO_WEB, _SECRET, _address_public, _pinned_address, _private, _target,
)
from studio_tools import _UNSAFE


MAX_URLS = 6
MAX_DOWNLOADS = 4
MAX_FILE_BYTES = 6 * 1024 * 1024
MAX_TOTAL_BYTES = 12 * 1024 * 1024
DOWNLOAD_TIMEOUT = 8

_URL = re.compile(r"""(?i)(?<![\w+:/@.-])https?://[^\s`<>"'|]+""")
_IP = re.compile(r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b")
_PRIVATE_PATH = re.compile(
    r"(?i)(?:^|[/\\])(?:\.env(?:\.[^/\\]+)?|\.git|credentials?|secrets?|private|"
    r"access[-_]?tokens?|session|id_rsa)(?=$|[/\\;])"
)
_PRIVATE_PARAMS = _AUTH_PARAMS | {
    "authorization", "bearer", "passwd", "cookie", "accesskey", "accesskeyid", "awsaccesskeyid",
    "keypairid", "email", "phone", "username", "iban", "codicefiscale",
}
_TOKEN = re.compile(r"(?i)\b(?:github_pat_[\w-]{15,}|eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,})\b")

_UNAVAILABLE = "Risorsa web non disponibile per lo spazio di lavoro."
_BUDGET = "Limite di download dello spazio di lavoro raggiunto."


def _decoded(value: str) -> str:
    for _ in range(4):
        decoded = unquote(value, errors="strict")
        if decoded == value:
            return decoded
        value = decoded
    raise ValueError


def _owned(host: str) -> bool:
    protected = os.getenv("STUDIO_PROTECTED_HOSTS", "protected.example.org").lower().split()
    if any(host == entry or host.endswith("." + entry) for entry in protected):
        return True
    for name in ("CHAT_ROUTER_ORIGIN", "CHAT_WEB_ORIGIN"):
        try:
            origin = urlsplit(os.getenv(name, "")).hostname
        except ValueError:
            continue
        if origin and host == origin.lower().rstrip("."):
            return True
    return False


def _public_target(url):
    host, parsed, _ = _target(url)
    decoded_path = _decoded(parsed.path)
    decoded_query = _decoded(parsed.query)
    disclosed = host + decoded_path + "?" + decoded_query
    if (_owned(host) or _UNSAFE.search(disclosed) or _SECRET.search(disclosed)
            or _INTERNAL.search(disclosed) or _INTERNAL.search(decoded_path)
            or _PRIVATE_PATH.search(decoded_path) or _TOKEN.search(disclosed)):
        raise ValueError
    # Also validate decoded key names, including aliases separated by punctuation.
    for key, value in parse_qsl(decoded_query.replace(";", "&"), keep_blank_values=True, max_num_fields=40):
        name = re.sub(r"[^a-z0-9]", "", key.casefold())
        if (name in _PRIVATE_PARAMS or name.startswith(("xamz", "xgoog"))
                or name.endswith(("token", "secret", "signature", "session", "credential", "password", "cookie"))
                or _SECRET.search(value) or _INTERNAL.search(value)):
            raise ValueError
    for match in _IP.finditer(disclosed):
        try:
            address = ipaddress.ip_address(match[0])
        except ValueError:
            continue
        if not _address_public(address):
            raise ValueError
    return host, parsed._replace(fragment="")


def _text_url(token: str) -> str:
    # Prose and Markdown may wrap a URI. Retain parentheses that belong to it.
    while True:
        before = token
        token = token.rstrip(".,;!?")
        for opening, closing in (("(", ")"), ("[", "]"), ("{", "}")):
            if token.endswith(closing) and token.count(closing) > token.count(opening):
                token = token[:-1]
        if token == before:
            return token


def allowed_urls(question: str, events: Iterable[Mapping], *, web: bool = True) -> list[str]:
    """Use the original user text and server-generated results for this turn only."""
    if not web or not isinstance(question, str) or _NO_WEB.search(" ".join(question.split())):
        return []
    # The search privacy check applies to prose. Inspect URI components separately
    # so public data endpoints can carry ordinary query parameters.
    if _private(_URL.sub(" ", question)):
        return []
    approved = {}

    def add(url):
        try:
            _, parsed = _public_target(url)
        except (ValueError, UnicodeError):
            return
        approved[parsed.geturl()] = None

    for match in _URL.finditer(question):
        add(_text_url(match[0]))
        if len(approved) == MAX_URLS:
            return list(approved)
    for event in events:
        if isinstance(event, Mapping) and event.get("kind") == "result" and event.get("full") is True:
            add(event.get("url"))
            if len(approved) == MAX_URLS:
                break
    return list(approved)


class Reader:
    def __init__(self, urls: Sequence[str], emit: Callable[[dict], Awaitable[None]]):
        self._urls = tuple(urls[:MAX_URLS])
        self._emit = emit
        self._cache: dict[str, bytes] = {}
        self._attempts = 0
        self._remaining = MAX_TOTAL_BYTES
        self._lock = asyncio.Lock()

    async def get(self, index: int) -> bytes:
        if type(index) is not int or not 1 <= index <= len(self._urls):
            raise ValueError(_UNAVAILABLE)
        url = self._urls[index - 1]
        async with self._lock:
            if url in self._cache:
                return self._cache[url]
            if self._attempts >= MAX_DOWNLOADS or self._remaining == 0:
                raise ValueError(_BUDGET)
            try:
                host, parsed = _public_target(url)
                self._attempts += 1
                async with asyncio.timeout(DOWNLOAD_TIMEOUT):
                    payload = await self._download(host, parsed)
            except (TimeoutError, httpx.HTTPError, httpx.InvalidURL, OSError, ValueError,
                    AssertionError, LookupError):
                raise ValueError(_UNAVAILABLE) from None
            await self._emit({"kind": "workspace", "action": "fetch", "label": f"Risorsa letta · {host}",
                              "url": parsed.geturl()})
            self._cache[url] = payload
            return payload

    async def _download(self, host, parsed):
        # Match the research reader's pinned IP origin, Host and TLS SNI. A
        # fresh client has no cookies, proxy, credentials or prior request state.
        ip = await _pinned_address(host)
        endpoint = httpx.URL(parsed.geturl()).copy_with(host=ip)
        headers = {"Host": host, "Accept": "*/*", "Accept-Encoding": "identity",
                   "User-Agent": "StrataWorkspace/1.0", "Connection": "close"}
        limit = min(MAX_FILE_BYTES, self._remaining)
        body = bytearray()
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=6) as client:
            async with client.stream("GET", endpoint, headers=headers,
                                     extensions={"sni_hostname": host}) as response:
                if (response.status_code != 200
                        or response.headers.get("content-encoding", "identity").lower() != "identity"):
                    raise ValueError
                length = response.headers.get("content-length")
                if length is not None and (not length.isascii() or not length.isdecimal()
                                           or int(length) > limit):
                    raise ValueError
                async for chunk in response.aiter_bytes():
                    self._remaining = max(0, self._remaining - len(chunk))
                    if len(body) + len(chunk) > limit:
                        raise ValueError
                    body.extend(chunk)
        return bytes(body)
