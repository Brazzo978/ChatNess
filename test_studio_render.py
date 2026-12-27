import asyncio
import base64
import importlib.util
import io
import json
from pathlib import Path
import socket
import struct
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image

import studio_render as render


_GUEST_PATH = Path(__file__).resolve().parent / "workspace" / "render.py"
_GUEST_SPEC = importlib.util.spec_from_file_location("guest_render", _GUEST_PATH)
guest = importlib.util.module_from_spec(_GUEST_SPEC)
_GUEST_SPEC.loader.exec_module(guest)
ROOT = "https://data.example.org/page"
SCRIPT = "https://data.example.org/main.js"
IP = "93.184.215.14"


def screenshot_png(size=render.VIEWPORT):
    buffer = io.BytesIO()
    Image.new("RGB", size, "#3178a4").save(buffer, format="PNG")
    return buffer.getvalue()


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


class Gateway(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.clients = []
        self.original_client = httpx.AsyncClient
        self.resolve = AsyncMock(return_value=IP)
        patcher = patch.object(render, "_pinned_address", self.resolve)
        patcher.start()
        self.addCleanup(patcher.stop)

    def transport(self, responses):
        responses = iter(responses)

        async def handler(request):
            self.requests.append(request)
            return next(responses)

        def client(**kwargs):
            self.clients.append(kwargs)
            return self.original_client(transport=httpx.MockTransport(handler), **kwargs)

        return patch.object(render.httpx, "AsyncClient", side_effect=client)

    def vm(self, run):
        return patch.dict(sys.modules, {"studio_vm": types.SimpleNamespace(run=run)})

    async def test_passes_public_html_to_vm_and_pins_gets_to_one_ip(self):
        async def run(job, resource):
            self.assertEqual(job, {"mode": "render", "url": ROOT, "html": "<p>initial</p>"})
            script = await resource({"kind": "resource", "url": SCRIPT + "?v=1#fragment"})
            self.assertEqual(script, {"kind": "resource", "ok": True, "content_type": "text/javascript; charset=utf-8",
                                      "body": base64.b64encode(b"javascript fixture").decode("ascii")})
            data = await resource({"kind": "resource", "url": "https://data.example.org:443/info"})
            self.assertEqual(data["content_type"], "application/ld+json")
            return {"kind": "result", "ok": True, "html": "<p>hydrated</p>"}

        responses = [
            httpx.Response(200, headers={"Content-Type": 'Text/JavaScript; charset="UTF-8"; junk=1',
                                         "Set-Cookie": "sid=fixture"},
                           stream=Chunks([b"javascript fixture"])),
            httpx.Response(200, headers={"Content-Type": "application/ld+json"}, stream=Chunks([b"{}"])),
        ]
        with self.vm(run), self.transport(responses):
            self.assertEqual(await render.page(ROOT + "#heading", "<p>initial</p>"), "<p>hydrated</p>")
        self.resolve.assert_awaited_once_with("data.example.org")
        self.assertEqual([str(req.url) for req in self.requests], [f"https://{IP}/main.js?v=1", f"https://{IP}/info"])
        for request, options in zip(self.requests, self.clients):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.content, b"")
            self.assertEqual(request.headers["host"], "data.example.org")
            self.assertEqual(request.extensions["sni_hostname"], "data.example.org")
            self.assertEqual(request.headers["accept-encoding"], "identity")
            self.assertTrue({"cookie", "authorization", "origin", "referer", "proxy-authorization"}
                            .isdisjoint(request.headers))
            self.assertIs(options["trust_env"], False)
            self.assertIs(options["follow_redirects"], False)

    async def test_rejects_untrusted_root_and_guest_requests_before_network(self):
        run = AsyncMock()
        bad_root = [
            "http://data.example.org/page",
            "https://127.0.0.1/page",
            "https://chat.protected.example.org/page",
            "https://data.example.org/?token=fixture",
        ]
        with self.vm(run):
            for url in bad_root:
                self.assertEqual(await render.page(url, "<p>fixture</p>"), "")
            self.assertEqual(await render.page(ROOT, "é" * render.HTML_BYTES), "")
            self.assertEqual(await render.page(ROOT, "\ud800"), "")
        run.assert_not_called()

        broker = render._Resources("data.example.org")
        for message in (
            None,
            {"kind": "resource"},
            {"kind": "resource", "url": SCRIPT, "method": "POST"},
            {"kind": "resource", "url": SCRIPT, "cookie": "sid=fixture"},
            {"kind": "fetch", "url": SCRIPT},
            {"kind": "resource", "url": "https://different.example.org/script.js"},
            {"kind": "resource", "url": "http://data.example.org/script.js"},
            {"kind": "resource", "url": "https://data.example.org:444/script.js"},
            {"kind": "resource", "url": "https://data.example.org/private/script.js"},
            {"kind": "resource", "url": "https://data.example.org/main.js?%2574oken=fixture"},
        ):
            with self.subTest(message=message):
                self.assertEqual(await broker.get(message), {"kind": "resource", "ok": False})
        self.resolve.assert_not_called()

    async def test_rejects_mixed_dns_answers_without_connection(self):
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (IP, 443)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443)),
        ]
        broker = render._Resources("data.example.org")
        from studio_research import _pinned_address

        loop = asyncio.get_running_loop()
        with patch.object(render, "_pinned_address", _pinned_address), \
                patch.object(loop, "getaddrinfo", new=AsyncMock(return_value=records)) as dns, self.transport([]):
            for _ in range(2):
                self.assertFalse((await broker.get({"kind": "resource", "url": SCRIPT}))["ok"])
        dns.assert_awaited_once()
        self.assertEqual(dns.await_args.args, ("data.example.org.", 443))
        self.assertEqual(self.requests, [])

    async def test_never_follows_redirects_or_accepts_unexpected_responses(self):
        cases = [
            (302, {"Location": "https://data.example.org/other.js"}),
            (200, {"Content-Type": "text/javascript", "Content-Encoding": "gzip"}),
            (200, {"Content-Type": "video/mp4"}),
            (200, {"Content-Type": "text/javascript", "Content-Length": "1048576"}),
        ]
        responses = [httpx.Response(status, headers=headers, stream=Chunks([b"fixture"])) for status, headers in cases]
        broker = render._Resources("data.example.org")
        with patch.object(render, "MAX_REQUESTS", len(cases)), self.transport(responses):
            for _ in range(len(cases) + 1):
                self.assertEqual(await broker.get({"kind": "resource", "url": SCRIPT}),
                                 {"kind": "resource", "ok": False})
        self.assertEqual(len(self.requests), len(cases))
        self.assertTrue(all(request.url.path == "/main.js" for request in self.requests))

    async def test_budgets_include_oversized_failed_stream_and_are_atomic(self):
        with patch.multiple(render, RESOURCE_BYTES=6, TOTAL_BYTES=13):
            broker = render._Resources("data.example.org")
        responses = [httpx.Response(200, headers={"Content-Type": "text/css"}, stream=Chunks(parts))
                     for parts in ([b"abcde", b"zz"], [b"123456"])]
        with patch.object(render, "RESOURCE_BYTES", 6), self.transport(responses):
            first = await broker.get({"kind": "resource", "url": SCRIPT})
            second = await broker.get({"kind": "resource", "url": SCRIPT})
            third = await broker.get({"kind": "resource", "url": SCRIPT})
        self.assertFalse(first["ok"])
        self.assertEqual(base64.b64decode(second["body"]), b"123456")
        self.assertFalse(third["ok"])
        self.assertEqual(broker.remaining, 0)
        self.assertEqual(len(self.requests), 2)

    async def test_falls_back_on_timeouts_and_malformed_results(self):
        async def blocked(*_):
            await asyncio.Future()

        with self.vm(blocked), patch.object(render, "RENDER_TIMEOUT", 0.01):
            self.assertEqual(await render.page(ROOT, "<p>fixture</p>"), "")
        for result in ({}, {"kind": "result", "ok": 1, "html": "<p>fixture</p>"},
                       {"kind": "result", "ok": True, "html": "é" * render.HTML_BYTES},
                       {"kind": "result", "ok": True, "html": "\ud800"}):
            with self.vm(AsyncMock(return_value=result)):
                self.assertEqual(await render.page(ROOT, "<p>fixture</p>"), "")
        with self.vm(AsyncMock(return_value={"kind": "result", "ok": True, "html": "<p>fixture</p>"})):
            self.assertEqual(await render.page(ROOT, "<p>fixture</p>"), "<p>fixture</p>")

    async def test_capture_hands_actions_over_only_when_network_is_sealed(self):
        steps = [{"kind": "click", "label": "  Dati  tecnici  "},
                 {"kind": "fill", "label": "Nome", "value": "valore locale"}]
        expected = ["click: Dati tecnici", "fill: Nome"]
        png = screenshot_png()
        image = {"kind": "resource", "url": "https://data.example.org/header.png"}

        async def run(job, handler):
            self.assertEqual(job, {"mode": "render", "url": ROOT, "html": "<p>fixture</p>", "actions": True})
            self.assertEqual((await handler(image))["content_type"], "image/png")
            offline = await handler({"kind": "offline"})
            self.assertEqual(offline, {"kind": "offline", "ok": True, "actions": [
                {"kind": "click", "label": "Dati tecnici"}, steps[1],
            ]})
            self.assertEqual(await handler({"kind": "offline"}), {"kind": "offline", "ok": False})
            self.assertEqual(await handler(image), {"kind": "resource", "ok": False})
            return {"kind": "result", "ok": True, "html": "<p>Dati aperti</p>",
                    "png": base64.b64encode(png).decode(), "actions": expected}

        with self.vm(run), self.transport([
            httpx.Response(200, headers={"Content-Type": "image/png"}, stream=Chunks([b"image fixture"])),
        ]):
            self.assertEqual(await render.capture(ROOT, "<p>fixture</p>", steps),
                             {"html": "<p>Dati aperti</p>", "png": png, "actions": expected})
        self.assertEqual(len(self.requests), 1)

    async def test_capture_needs_seal_exact_action_results_and_a_decodable_screenshot(self):
        png = screenshot_png()
        broken = bytearray(png)
        broken[len(broken) // 2] ^= 0x80
        wrong_size = screenshot_png((1, 1))
        cases = [
            (False, png, []),
            (True, png, ["click: imprevisto"]),
            (True, wrong_size, []),
            (True, broken, []),
            (True, png + b"trailing", []),
        ]
        for seal, attachment, actions in cases:
            async def run(job, handler):
                if seal:
                    self.assertTrue((await handler({"kind": "offline"}))["ok"])
                return {"kind": "result", "ok": True, "html": "", "actions": actions,
                        "png": base64.b64encode(attachment).decode()}

            with self.subTest(seal=seal, size=len(attachment), actions=actions), self.vm(run):
                with self.assertRaisesRegex(ValueError, "Cattura della pagina"):
                    await render.capture(ROOT, "<p>fixture</p>", [])

    async def test_capture_rejects_nonlocal_or_ambiguous_action_specs_before_vm(self):
        run = AsyncMock()
        invalid = (
            None,
            [{"kind": "submit", "label": "Invia"}],
            [{"kind": "click", "label": "More", "url": ROOT}],
            [{"kind": "click", "label": " \t"}],
            [{"kind": "fill", "label": "Name", "value": "x" * 201}],
            [{"kind": "fill", "label": "Name", "value": "\ud800"}],
            [{"kind": "click", "label": "More"}] * 5,
        )
        with self.vm(run):
            for actions in invalid:
                with self.subTest(actions=actions), self.assertRaises(ValueError):
                    await render.capture(ROOT, "<p>fixture</p>", actions)
        run.assert_not_called()


class GuestFrames(unittest.IsolatedAsyncioTestCase):
    async def test_accepts_only_bounded_base64_response_and_produces_framed_url(self):
        responses = [
            {"kind": "resource", "ok": True, "content_type": "text/css", "body": "YQ=="},
            {"kind": "resource", "ok": True, "content_type": "text/css", "body": "@@@@"},
            {"kind": "resource", "ok": True, "content_type": "text/css\r\nX-Test: value", "body": "YQ=="},
        ]
        reader = asyncio.StreamReader()
        writer = types.SimpleNamespace(write=unittest.mock.Mock(), drain=AsyncMock())
        broker = guest._Broker(reader, writer)
        for response in responses:
            raw = json.dumps(response).encode()
            reader.feed_data(struct.pack(">I", len(raw)) + raw)
        self.assertEqual(await broker.resource(SCRIPT), ("text/css", b"a"))
        self.assertIsNone(await broker.resource(SCRIPT))
        self.assertIsNone(await broker.resource(SCRIPT))
        for call in writer.write.call_args_list:
            frame, = call.args
            self.assertEqual(struct.unpack(">I", frame[:4]), (len(frame) - 4,))
            self.assertEqual(json.loads(frame[4:]), {"kind": "resource", "url": SCRIPT})
        self.assertEqual(broker.pending, 0)

    async def test_closes_broker_to_future_requests_if_response_framing_is_invalid(self):
        reader = asyncio.StreamReader()
        writer = types.SimpleNamespace(write=unittest.mock.Mock(), drain=AsyncMock())
        broker = guest._Broker(reader, writer)
        reader.feed_data(struct.pack(">I", guest.FRAME_BYTES + 1))
        self.assertIsNone(await broker.resource(SCRIPT))
        self.assertIsNone(await broker.resource(SCRIPT))
        writer.write.assert_called_once()

    async def test_guest_requires_offline_ack_and_never_asks_for_resources_afterward(self):
        reader = asyncio.StreamReader()
        writer = types.SimpleNamespace(write=unittest.mock.Mock(), drain=AsyncMock())
        broker = guest._Broker(reader, writer)
        actions = [{"kind": "fill", "label": "Nome", "value": "locale"}]
        raw = json.dumps({"kind": "offline", "ok": True, "actions": actions}).encode()
        reader.feed_data(struct.pack(">I", len(raw)) + raw)
        self.assertEqual(await broker.offline_actions(), actions)
        self.assertIsNone(await broker.resource(SCRIPT))
        with self.assertRaises(ValueError):
            await broker.offline_actions()
        writer.write.assert_called_once()
        self.assertEqual(json.loads(writer.write.call_args.args[0][4:]), {"kind": "offline"})


if __name__ == "__main__":
    unittest.main()
