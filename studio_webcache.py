"""Optional shared cache for the research reader's fixed, anonymous HTTPS GETs.

Call only for approved public targets after the reader's URL and DNS checks.
The cache accepts complete HTML responses declared shareable by the origin.
It never receives search terms, questions, credentials, or user/session IDs.
"""

import asyncio
from collections.abc import Mapping
from email.utils import parsedate_to_datetime
import hashlib
import os
import re
import time
from urllib.parse import urlsplit


SOCKET_ENV = "STRATA_WEBCACHE_SOCKET"
MAX_BODY = 384 * 1024
MAX_TTL = 900
_DEFAULT_TTL = 300
_IO_TIMEOUT = 0.05
_KEY_PREFIX = b"strata:web:v1:"
_CHARSETS = {"utf-8", "utf8", "iso-8859-1", "windows-1252", "us-ascii"}
_MAX_VALUE = MAX_BODY + max(map(len, _CHARSETS)) + 1
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?::443)?(?:/[a-zA-Z0-9._~/-]*)?")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_SENSITIVE = set("""
    accesstoken account accounts admin api apikey auth authenticate authorize bearer
    callback cart checkout code credential credentials csrf dashboard download drive
    files forgot invite login logout mailbox member members my oauth oauth2 password
    passwordreset private profile recover recovery refreshtoken signed signature
    register reset search secret session sessionid settings share shared signin signout
    signup sso subscription token tokens user users verify webmail
""".split())
_DIRECTIVE = re.compile(r'([a-z0-9_-]+)(?:\s*=\s*("[^"]*"|[a-z0-9_-]+))?')
_OPAQUE_PATH = re.compile(
    r"[a-f0-9]{16,}|[a-z0-9]{24,}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I
)
_DENY_HEADERS = {
    "content-disposition", "content-range", "location", "refresh",
    "cookie", "set-cookie", "set-cookie2", "www-authenticate", "proxy-authenticate",
}
# All three request headers are fixed for the sole caller of this cache.
_FIXED_VARY = {"accept", "accept-encoding", "user-agent"}


def _key(url: str) -> bytes | None:
    # Exclude encoded paths, query strings, userinfo, fragments and opaque IDs.
    if len(url) > 1024 or not _URL.fullmatch(url):
        return None
    target = urlsplit(url)
    host = target.hostname
    if not host or not re.fullmatch(r".+\.[a-z]{2,63}", host):
        return None
    if host.endswith((".internal", ".invalid", ".lan", ".local", ".localhost", ".localdomain",
                      ".onion", ".test", ".corp", ".home.arpa")):
        return None
    labels = host.split(".")
    if len(host) > 253 or not all(_HOST_LABEL.fullmatch(label) for label in labels):
        return None
    segments = target.path.split("/")
    if any(segment in {".", ".."} for segment in segments):
        return None
    text = host + "/" + target.path.lower()
    if _SENSITIVE.intersection(re.split(r"[^a-z0-9]+", text)):
        return None
    if _OPAQUE_PATH.search(target.path):
        return None
    canonical_url = f"https://{host}{target.path or '/'}"
    return _KEY_PREFIX + hashlib.sha256(canonical_url.encode("ascii")).hexdigest().encode("ascii")


def _number(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,10}", value):
        raise ValueError
    return int(value)


def _date(value: str) -> float:
    parsed = parsedate_to_datetime(value)
    if parsed.tzinfo is None:
        raise ValueError
    return parsed.timestamp()


def _ttl(headers: dict[str, str]) -> int:
    if _DENY_HEADERS.intersection(headers):
        return 0
    if "no-cache" in headers.get("pragma", "").lower():
        return 0
    vary = headers.get("vary", "").lower().split(",")
    if any(field.strip() and field.strip() not in _FIXED_VARY for field in vary):
        return 0

    directives = {}
    for part in headers.get("cache-control", "").lower().split(","):
        match = _DIRECTIVE.fullmatch(part.strip())
        if not match or match[1] in directives:
            return 0
        directives[match[1]] = match[2]
    if {"private", "no-store", "no-cache"}.intersection(directives):
        return 0
    explicitly_public = "public" in directives and directives["public"] is None
    if not explicitly_public and "s-maxage" not in directives:
        return 0

    try:
        now = time.time()
        date = _date(headers["date"]) if "date" in headers else now
        age = max(_number(headers.get("age", "0")), now - date)
        for name in ("s-maxage", "max-age"):
            if name in directives:
                value = directives[name]
                if value is None:
                    return 0
                freshness = _number(value[1:-1] if value.startswith('"') else value)
                break
        else:
            freshness = _date(headers["expires"]) - date if "expires" in headers else _DEFAULT_TTL
        return max(0, min(MAX_TTL, int(freshness - age)))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def _wire(parts: tuple[bytes, ...]) -> bytes:
    return b"".join([
        b"*%d\r\n" % len(parts),
        *(b"$%d\r\n%s\r\n" % (len(part), part) for part in parts),
    ])


async def _exchange(path: str, *parts: bytes) -> bytes | None:
    """One bounded RESP2 exchange. Unsupported replies count as a miss."""
    connect = getattr(asyncio, "open_unix_connection", None)
    if connect is None:
        return None
    try:
        async with asyncio.timeout(_IO_TIMEOUT):
            reader, writer = await connect(path, limit=64)
            try:
                writer.write(_wire(parts))
                await writer.drain()
                prefix = await reader.readuntil(b"\r\n")
                if parts[0] == b"SET":
                    return b"OK" if prefix == b"+OK\r\n" else None
                length = prefix[1:-2]
                if not prefix.startswith(b"$") or not length.isdigit() or len(length) > 6:
                    return None
                size = int(length)
                if not 0 < size <= _MAX_VALUE:
                    return None
                data = await reader.readexactly(size + 2)
                return data[:-2] if data[-2:] == b"\r\n" else None
            finally:
                # A peer that stops reading must not keep buffered writes alive.
                writer.transport.abort()
    except (OSError, TimeoutError, ValueError, NotImplementedError,
            asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        return None


def _socket_path() -> str:
    path = os.environ.get(SOCKET_ENV, "")
    return path if path.startswith("/") and "\x00" not in path else ""


async def get(url: str) -> tuple[bytes, str] | None:
    """Return a cached (body, charset) or None after the reader's safety checks."""
    path = _socket_path()
    key = _key(url) if path else None
    if not key:
        return None
    value = await _exchange(path, b"GET", key)
    if not value:
        return None
    encoding, _, body = value.partition(b"\n")
    charset = encoding.decode("ascii", errors="replace")
    if charset in _CHARSETS and 0 < len(body) <= MAX_BODY:
        return body, charset
    return None


async def put(url: str, *, status_code: int, headers: Mapping[str, str], body: bytes,
              charset: str, complete: bool) -> bool:
    """Store a complete, anonymously fetched HTML response with an atomic TTL."""
    path = _socket_path()
    key = _key(url) if path else None
    if not key or status_code != 200 or not complete or not 0 < len(body) <= MAX_BODY:
        return False
    if charset not in _CHARSETS or b"\x00" in body:
        return False
    fields = {}
    for name, value in headers.items():
        name = name.lower()
        fields[name] = f"{fields[name]},{value}" if name in fields else value
    if fields.get("content-type", "").split(";", 1)[0].strip().lower() != "text/html":
        return False
    if fields.get("content-encoding", "identity").strip().lower() != "identity":
        return False
    try:
        if "content-length" in fields and _number(fields["content-length"]) != len(body):
            return False
        body.decode(charset)
    except ValueError:
        return False
    ttl = _ttl(fields)
    if not ttl:
        return False
    value = charset.encode("ascii") + b"\n" + body
    reply = await _exchange(path, b"SET", key, value, b"EX", str(ttl).encode("ascii"))
    return reply == b"OK"
