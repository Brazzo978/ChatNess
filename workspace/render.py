"""Playwright reader for a disposable VM with no network or user files."""

import asyncio
import base64
import json
import os
from pathlib import Path
import socket
import struct
from urllib.parse import urlsplit


FRAME_BYTES = 4 * 1024 * 1024
HTML_BYTES = 512 * 1024
RESOURCE_BYTES = 512 * 1024
MAX_REQUESTS = 12
RENDER_TIMEOUT = 8
CAPTURE_TIMEOUT = 12
MAX_PNG_BYTES = 18 * 1024**2 // 10
VIEWPORT = {"width": 1280, "height": 800}
_CSP = (
    "sandbox allow-scripts allow-same-origin; default-src 'none'; "
    "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'self'; form-action 'none'; frame-src 'none'; "
    "worker-src 'none'; object-src 'none'; media-src 'none'"
)
_RESOURCE_TYPES = {"script", "stylesheet", "fetch", "xhr"}
_CAPTURE_TYPES = _RESOURCE_TYPES | {"image", "font"}
_CAPTURE_CSP = _CSP + "; img-src 'self' data:; font-src 'self'"

# Evaluate in an isolated Chromium world. Page scripts can change the DOM but
# cannot replace the DOM methods or text escaping used by the reader.
_SNAPSHOT = r"""
function (visibleOnly) {
    const blocks = new Set((
        'h1 h2 h3 h4 h5 h6 main article section dt dd p br li tr div table ' +
        'blockquote pre code ol ul td th strong b em i a span'
    ).split(' '));
    const skip = new Set((
        'head script style noscript svg math nav footer form template iframe ' +
        'aside canvas object video audio textarea select input button embed'
    ).split(' '));
    const escape = s => s.replace(/[&<>]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]));
    const output = [];
    let remaining = 120000;
    let visited = 0;
    let hasText = false;

    function add(value) {
        output.push(value);
        remaining -= value.length;
    }

    function walk(node, depth) {
        visited++;
        if (node.nodeType === Node.TEXT_NODE) {
            const raw = node.data.slice(0, remaining - 1024);
            let text = escape(raw.toWellFormed());
            if (text.length > remaining - 1024) {
                text = escape(raw.slice(0, Math.floor((remaining - 1024) / 5)).toWellFormed());
            }
            if (text.trim()) hasText = true;
            add(text);
            return;
        }
        if (node.nodeType !== Node.ELEMENT_NODE || depth >= 80) return;
        const tag = node.localName;
        const role = node.getAttribute('role');
        if (node.namespaceURI !== 'http://www.w3.org/1999/xhtml' || skip.has(tag) ||
            node.hidden || node.getAttribute('aria-hidden') === 'true' ||
            role === 'navigation' || role === 'contentinfo') return;
        if (visibleOnly) {
            const style = getComputedStyle(node);
            if (style.display === 'none' || style.visibility === 'hidden' ||
                style.contentVisibility === 'hidden') return;
            if (tag === 'details' && !node.open) {
                const summary = node.querySelector(':scope > summary');
                if (summary) walk(summary, depth + 1);
                return;
            }
        }

        const keep = blocks.has(tag) || (visibleOnly && tag === 'summary');
        if (keep) add('<' + tag + '>');
        for (let child = node.firstChild; child && remaining > 1024 && visited < 20000; child = child.nextSibling) {
            walk(child, depth + 1);
        }
        if (keep && tag !== 'br') add('</' + tag + '>');
    }

    if (document.body) walk(document.body, 0);
    return hasText ? '<html><body>' + output.join('') + '</body></html>' : '';
}
"""

_INTERACTION = r"""
async function (action) {
    const normalize = s => s.replace(/\s+/g, ' ').trim();
    const visible = el => {
        if (!el || el.closest('[inert], [aria-hidden="true"]') ||
            !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
        const rect = el.getBoundingClientRect();
        return rect.width > 1 && rect.height > 1;
    };
    const scroll = el => el.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
    const unique = selector => {
        const matches = [];
        for (const el of document.querySelectorAll(selector)) {
            if (el instanceof HTMLElement && visible(el) && normalize(el.innerText) === action.label) {
                matches.push(el);
                if (matches.length > 1) return null;
            }
        }
        return matches[0] ?? null;
    };

    if (action.kind === 'fill') {
        const label = unique('label');
        const field = label?.control;
        const input = field instanceof HTMLInputElement;
        const area = field instanceof HTMLTextAreaElement;
        const types = new Set(['text', 'search', 'email', 'tel', 'url', 'number']);
        if ((!area && !(input && types.has(field.type))) || !visible(field) ||
            field.matches(':disabled, [readonly]') || field.closest('[aria-disabled="true"]') ||
            (field.maxLength >= 0 && action.value.length > field.maxLength)) return false;
        const hints = [action.label, field.name, field.id, field.autocomplete].join(' ');
        if (/pass(?:word|code|wd)|\bpin\b|\botp\b|one-time-code|secret|segreto|cc-|iban|api[-_ ]?key|token/i.test(hints)) {
            return false;
        }
        scroll(field);
        const proto = input ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(field, action.value);
        if (field.value !== action.value) return false;
        field.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
        field.dispatchEvent(new Event('change', {bubbles: true}));
        await new Promise(resolve => setTimeout(resolve, 120));
        return field.isConnected && field.value === action.value;
    }

    if (action.kind !== 'click') return false;
    const control = unique('details > summary, [role="tab"], button[aria-expanded][aria-controls]');
    if (!control || control.closest('a, [aria-disabled="true"]') || control.matches(':disabled')) return false;
    if (control.localName === 'summary') {
        const details = control.parentElement;
        if ([...details.children].find(el => el.localName === 'summary') !== control) return false;
        details.open = true;
        scroll(control);
        return details.open;
    }

    const tab = control.getAttribute('role') === 'tab';
    const identifiesState = tab ? 'aria-selected' : 'aria-expanded';
    if ((tab && (!control.closest('[role="tablist"]') ||
                 !['button', 'div', 'span'].includes(control.localName))) ||
        (control.localName === 'button' && control.form && control.type !== 'button') ||
        (control.hasAttribute('aria-haspopup') && control.getAttribute('aria-haspopup') !== 'false')) return false;
    const panelId = control.getAttribute('aria-controls');
    const panel = panelId && document.getElementById(panelId);
    if (!panel || panel === control || panel.contains(control)) return false;
    scroll(control);
    if (control.getAttribute(identifiesState) !== 'true') control.click();
    await new Promise(resolve => setTimeout(resolve, 180));
    return control.isConnected && control.getAttribute(identifiesState) === 'true' &&
        visible(document.getElementById(panelId));
}
"""


def _origin(url):
    if not isinstance(url, str) or len(url) > 1024:
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme == "https" and parts.hostname and parts.port in (None, 443)
                and parts.username is None and parts.password is None):
            return parts.hostname
    except ValueError:
        pass
    return None


class _Broker:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.lock = asyncio.Lock()
        self.pending = 0
        self.attempts = 0
        self.broken = False
        self.sealed = False

    async def send(self, message):
        raw = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > FRAME_BYTES:
            raise ValueError
        self.writer.write(struct.pack(">I", len(raw)) + raw)
        await self.writer.drain()

    async def receive(self):
        size, = struct.unpack(">I", await self.reader.readexactly(4))
        if not 0 < size <= FRAME_BYTES:
            raise ValueError
        return json.loads(await self.reader.readexactly(size))

    async def resource(self, url):
        if self.attempts >= MAX_REQUESTS or self.broken or self.sealed:
            return None
        self.attempts += 1
        self.pending += 1
        try:
            async with self.lock:
                if self.broken or self.sealed:
                    return None
                response = await self._exchange({"kind": "resource", "url": url})
            if (not isinstance(response, dict) or response.get("kind") != "resource"
                    or response.get("ok") is not True):
                return None
            content_type = response.get("content_type")
            body = response.get("body")
            if (not isinstance(content_type, str) or not 1 <= len(content_type) <= 128
                    or not content_type.isascii() or not content_type.isprintable()
                    or not isinstance(body, str) or len(body) > 4 * ((RESOURCE_BYTES + 2) // 3)):
                return None
            try:
                raw = base64.b64decode(body, validate=True)
            except ValueError:
                return None
            return (content_type, raw) if len(raw) <= RESOURCE_BYTES else None
        finally:
            self.pending -= 1

    async def _exchange(self, message):
        try:
            async with asyncio.timeout(2.5):
                await self.send(message)
                return await self.receive()
        except asyncio.CancelledError:
            self.broken = True
            raise
        except (TimeoutError, EOFError, OSError, ValueError):
            self.broken = True
            return None

    async def offline_actions(self):
        if self.sealed:
            raise ValueError
        self.sealed = True
        async with self.lock:
            if self.broken:
                raise ValueError
            response = await self._exchange({"kind": "offline"})
        if (not isinstance(response, dict) or response.get("kind") != "offline"
                or response.get("ok") is not True or not isinstance(response.get("actions"), list)
                or len(response["actions"]) > 4):
            raise ValueError
        return response["actions"]


async def _isolated_world(context, page):
    cdp = await context.new_cdp_session(page)
    tree = await cdp.send("Page.getFrameTree")
    world = await cdp.send("Page.createIsolatedWorld", {
        "frameId": tree["frameTree"]["frame"]["id"],
        "worldName": "strata-readable-dom",
    })
    return cdp, world["executionContextId"]


async def _evaluate(cdp, world, declaration, argument):
    result = await cdp.send("Runtime.callFunctionOn", {
        "functionDeclaration": declaration,
        "executionContextId": world,
        "arguments": [{"value": argument}],
        "awaitPromise": True,
        "returnByValue": True,
    })
    return result.get("result", {}).get("value", "") if "exceptionDetails" not in result else ""


async def _render(url, html, broker, capture):
    from playwright.async_api import Error, TimeoutError as PlaywrightTimeout, async_playwright

    origin = _origin(url)
    if origin is None or not isinstance(html, str) or not 0 < len(html) <= HTML_BYTES:
        raise ValueError
    initial = html.encode("utf-8")
    if len(initial) > HTML_BYTES:
        raise ValueError

    async def block_socket(route):
        await route.close(code=1008)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path="/usr/bin/chromium", chromium_sandbox=True, timeout=3000,
            args=["--disable-dev-shm-usage", "--disable-setuid-sandbox",
                  "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND",
                  "--no-proxy-server"],
        )
        try:
            settings = {"viewport": VIEWPORT} if capture else {}
            context = await browser.new_context(accept_downloads=False, service_workers="block", **settings)
            await context.route_web_socket("**/*", block_socket)
            page = await context.new_page()
            opened = False

            async def close_popup(popup):
                await popup.close()

            context.on("page", close_popup)

            async def route_request(route):
                nonlocal opened
                request = route.request
                try:
                    if (broker.sealed or request.method != "GET" or _origin(request.url) != origin
                            or request.frame != page.main_frame):
                        await route.abort()
                    elif not opened and request.is_navigation_request():
                        opened = True
                        await route.fulfill(status=200, body=initial, headers={
                            "Content-Type": "text/html; charset=utf-8",
                            "Content-Security-Policy": _CAPTURE_CSP if capture else _CSP,
                            "Referrer-Policy": "no-referrer",
                            "X-Content-Type-Options": "nosniff",
                        })
                    elif (opened and not request.is_navigation_request()
                          and request.resource_type in (_CAPTURE_TYPES if capture else _RESOURCE_TYPES)):
                        resource = await broker.resource(request.url)
                        if resource is None:
                            await route.abort()
                        else:
                            content_type, body = resource
                            await route.fulfill(status=200, body=body, headers={
                                "Content-Type": content_type,
                                "X-Content-Type-Options": "nosniff",
                            })
                    else:
                        await route.abort()
                except Error:
                    # A request can disappear while the page is closing.
                    return

            await context.route("**/*", route_request)
            response = await page.goto(url, wait_until="commit", timeout=2500)
            if not opened or response is None or response.status != 200:
                raise ValueError
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=2300)
            except PlaywrightTimeout:
                pass
            # Give hydration and short-lived same-origin fetches time to update the DOM.
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 2
            await asyncio.sleep(0.65)
            while broker.pending and loop.time() < deadline:
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.10)
            if _origin(page.url) != origin:
                raise ValueError
            cdp, world = await _isolated_world(context, page)
            result = {}
            if capture:
                actions = await broker.offline_actions()
                completed = []
                for action in actions:
                    if await _evaluate(cdp, world, _INTERACTION, action) is not True:
                        raise ValueError
                    completed.append(f"{action['kind']}: {action['label']}")
                png = await page.screenshot(type="png", scale="css", animations="disabled", timeout=2500)
                if len(png) > MAX_PNG_BYTES:
                    raise ValueError
                result.update(png=base64.b64encode(png).decode("ascii"), actions=completed)
            snapshot = await _evaluate(cdp, world, _SNAPSHOT, capture)
            if (_origin(page.url) != origin or not isinstance(snapshot, str)
                    or len(snapshot.encode("utf-8")) > HTML_BYTES):
                raise ValueError
            return dict(result, kind="result", ok=capture or bool(snapshot), html=snapshot)
        finally:
            try:
                async with asyncio.timeout(0.5):
                    await browser.close()
            except (TimeoutError, Error):
                pass


async def main():
    conn = socket.socket(fileno=int(os.environ["STRATA_FD"]))
    conn.set_inheritable(False)
    reader, writer = await asyncio.open_connection(sock=conn, limit=FRAME_BYTES)
    broker = _Broker(reader, writer)
    result = {"kind": "result", "ok": False, "html": ""}
    try:
        try:
            with Path("/run/render.json").open("rb") as source:
                data = source.read(FRAME_BYTES + 1)
            if len(data) <= FRAME_BYTES:
                request = json.loads(data)
                if isinstance(request, dict) and request.get("mode") == "render":
                    capture = request.get("actions") is True
                    async with asyncio.timeout(CAPTURE_TIMEOUT if capture else RENDER_TIMEOUT):
                        result = await _render(request.get("url"), request.get("html"), broker, capture)
        except Exception:
            # The host gets a generic failure and can use the static document.
            pass
        async with asyncio.timeout(1):
            await broker.send(result)
    finally:
        writer.close()


if __name__ == "__main__":
    asyncio.run(main())
