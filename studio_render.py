"""Short-lived public web rendering. The guest has no network interface."""

import asyncio
import base64
import io
import re
from collections.abc import Mapping

import httpx

from studio_labnet import _public_target
from studio_research import _pinned_address


HTML_BYTES = 512 * 1024
RESOURCE_BYTES = 512 * 1024
TOTAL_BYTES = 2 * 1024 * 1024
MAX_REQUESTS = 12
MAX_ACTIONS = 4
MAX_PNG_BYTES = 18 * 1024**2 // 10
VIEWPORT = (1280, 800)
RESOURCE_TIMEOUT = 2
RENDER_TIMEOUT = 18
SLOT_TIMEOUT = 0.1
_SLOTS = asyncio.Semaphore(2)
_DENIED = {"kind": "resource", "ok": False}
_MIME = {
    "application/ecmascript", "application/javascript", "application/json",
    "application/x-javascript", "text/css", "text/ecmascript", "text/html",
    "text/javascript", "text/plain", "text/xml", "application/xml",
}
_CAPTURE_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/avif",
                 "font/woff", "font/woff2"}
_CHARSET = re.compile(r'(?:^|;)\s*charset\s*=\s*"?([a-z0-9-]+)"?\s*(?=;|$)', re.I)
_CHARSETS = {"utf-8", "utf8", "iso-8859-1", "windows-1252", "us-ascii"}


def _content_type(value, capture):
    mime = value.split(";", 1)[0].strip().lower()
    if capture and mime in _CAPTURE_MIME:
        return mime
    if mime not in _MIME and not re.fullmatch(r"application/[a-z0-9.+-]+\+json", mime):
        raise ValueError
    charset = _CHARSET.search(value)
    if charset and charset[1].lower() in _CHARSETS:
        return f"{mime}; charset={charset[1].lower()}"
    return mime


def _html_ok(html, *, allow_empty=False):
    return (isinstance(html, str) and (bool(html) or allow_empty) and len(html) <= HTML_BYTES
            and len(html.encode("utf-8")) <= HTML_BYTES)


def _actions(actions):
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
        raise ValueError("Sono consentite al massimo quattro interazioni locali.")
    normalized = []
    for action in actions:
        if not isinstance(action, dict) or action.get("kind") not in ("click", "fill"):
            raise ValueError("Interazione locale non valida.")
        kind = action["kind"]
        keys = {"kind", "label", "value"} if kind == "fill" else {"kind", "label"}
        label = action.get("label")
        if (action.keys() != keys or not isinstance(label, str) or not 1 <= len(label) <= 100
                or not all(char.isprintable() or char.isspace() for char in label)
                or not (label := " ".join(label.split()))):
            raise ValueError("Etichetta dell’interazione non valida.")
        step = {"kind": kind, "label": label}
        if kind == "fill":
            value = action["value"]
            if (not isinstance(value, str) or len(value) > 200
                    or not all(char.isprintable() or char in "\n\t" for char in value)):
                raise ValueError("Valore del campo non valido.")
            step["value"] = value
        normalized.append(step)
    return normalized


def _verified_png(encoded):
    from PIL import Image

    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_PNG_BYTES + 2) // 3):
        raise ValueError
    data = base64.b64decode(encoded, validate=True)
    expected_header = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                       + VIEWPORT[0].to_bytes(4, "big") + VIEWPORT[1].to_bytes(4, "big"))
    if (len(data) > MAX_PNG_BYTES or not data.startswith(expected_header)
            or not data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")):
        raise ValueError
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        if getattr(image, "is_animated", False):
            raise ValueError
        image.verify()
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        image.load()
    return data


class _Resources:
    def __init__(self, host, actions=None):
        self.host = host
        self.actions = actions
        self.sealed = False
        self.ip = None
        self.pin_attempted = False
        self.attempts = 0
        self.remaining = TOTAL_BYTES
        self.lock = asyncio.Lock()

    async def get(self, message):
        if message == {"kind": "offline"}:
            async with self.lock:
                if self.sealed or self.actions is None:
                    return {"kind": "offline", "ok": False}
                self.sealed = True
                return {"kind": "offline", "ok": True, "actions": self.actions}
        if (not isinstance(message, Mapping) or message.keys() != {"kind", "url"}
                or message["kind"] != "resource" or self.sealed):
            return _DENIED.copy()
        try:
            host, parsed = _public_target(message["url"])
        except (ValueError, UnicodeError):
            return _DENIED.copy()
        if host != self.host:
            return _DENIED.copy()

        async with self.lock:
            if self.sealed or self.attempts >= MAX_REQUESTS or not self.remaining:
                return _DENIED.copy()
            self.attempts += 1
            try:
                async with asyncio.timeout(RESOURCE_TIMEOUT):
                    if not self.pin_attempted:
                        self.pin_attempted = True
                        self.ip = await _pinned_address(self.host)
                    if self.ip is not None:
                        return await self._download(parsed.geturl())
            except (TimeoutError, httpx.HTTPError, httpx.InvalidURL, OSError, ValueError,
                    AssertionError, LookupError):
                pass
        return _DENIED.copy()

    async def _download(self, url):
        endpoint = httpx.URL(url).copy_with(host=self.ip)
        headers = {"Host": self.host, "Accept": "*/*", "Accept-Encoding": "identity",
                   "User-Agent": "StrataResearch/1.0", "Connection": "close"}
        limit = min(RESOURCE_BYTES, self.remaining)
        payload = bytearray()
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=RESOURCE_TIMEOUT) as client:
            async with client.stream("GET", endpoint, headers=headers,
                                     extensions={"sni_hostname": self.host}) as response:
                if (response.status_code != 200
                        or response.headers.get("content-encoding", "identity").lower() != "identity"):
                    raise ValueError
                content_type = _content_type(response.headers.get("content-type", ""), self.actions is not None)
                length = response.headers.get("content-length")
                if length is not None and (not length.isascii() or not length.isdecimal()
                                           or int(length) > limit):
                    raise ValueError
                async for chunk in response.aiter_raw():
                    self.remaining = max(0, self.remaining - len(chunk))
                    if len(payload) + len(chunk) > limit:
                        raise ValueError
                    payload.extend(chunk)
        return {"kind": "resource", "ok": True, "content_type": content_type,
                "body": base64.b64encode(payload).decode("ascii")}


async def _run(url, initial_html, actions=None):
    host, parsed = _public_target(url)
    if not _html_ok(initial_html):
        raise ValueError
    from studio_vm import run

    async with asyncio.timeout(SLOT_TIMEOUT):
        await _SLOTS.acquire()
    try:
        async with asyncio.timeout(RENDER_TIMEOUT):
            resources = _Resources(host, actions)
            job = {"mode": "render", "url": parsed.geturl(), "html": initial_html}
            if actions is not None:
                job["actions"] = True
            result = await run(job, resources.get)
            if (isinstance(result, Mapping) and result.get("kind") == "result"
                    and result.get("ok") is True and _html_ok(result.get("html"), allow_empty=actions is not None)
                    and (actions is None or resources.sealed)):
                return result
    finally:
        _SLOTS.release()
    raise ValueError


_RENDER_ERRORS = (ImportError, TimeoutError, OSError, ValueError, RuntimeError, EOFError, SyntaxError)


async def page(url: str, initial_html: str) -> str:
    """Render a document already opened by the public research reader."""
    try:
        return (await _run(url, initial_html))["html"]
    except _RENDER_ERRORS:
        return ""


async def capture(url: str, initial_html: str, actions: list) -> dict:
    """Open reversible controls and fill supported fields after the broker seals."""
    steps = _actions(actions)
    try:
        result = await _run(url, initial_html, steps)
        expected = [f"{step['kind']}: {step['label']}" for step in steps]
        if result.get("actions") != expected:
            raise ValueError
        png = await asyncio.to_thread(_verified_png, result.get("png"))
        return {"html": result["html"], "png": png, "actions": expected}
    except _RENDER_ERRORS:
        raise ValueError("Cattura della pagina o interazione locale non riuscita.") from None
