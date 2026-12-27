import asyncio
import socket
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import studio_labnet as net
from studio_research import _pinned_address


class AllowedUrls(unittest.TestCase):
    def test_only_explicit_text_and_verified_result_urls_in_order(self):
        explicit = "https://data.example.org/metrics.csv?year=2026&format=csv"
        read = "https://docs.example.org/source"
        events = [
            {"kind": "result", "full": False, "url": "https://example.org/snippet"},
            {"kind": "result", "full": "true", "url": "https://example.org/string"},
            {"kind": "result", "full": 1, "url": "https://example.org/integer"},
            {"kind": "assistant", "full": True, "url": "https://example.org/generated"},
            {"kind": "attachment", "full": True, "url": "https://example.org/attachment"},
            {"kind": "result", "full": True, "url": explicit, "excerpt": "https://example.org/injection"},
            {"kind": "result", "full": True, "url": read + "#section", "label": "https://example.org/title"},
        ]
        self.assertEqual(net.allowed_urls(f"Leggi i [dati]({explicit}).", events), [explicit, read])
        self.assertEqual(net.allowed_urls("Visita http://example.org/?q=https://example.com", []), [])
        self.assertEqual(net.allowed_urls("Vedi (https://example.org/a_(b)).", []), ["https://example.org/a_(b)"])

    def test_six_entries_and_opt_out(self):
        urls = [f"https://example.org/{i}" for i in range(9)]
        events = [{"kind": "result", "full": True, "url": url} for url in urls]
        self.assertEqual(net.allowed_urls(" ".join(urls[6:]), events), urls[6:] + urls[:3])
        self.assertEqual(net.allowed_urls(urls[0], events, web=False), [])
        self.assertEqual(net.allowed_urls(f"Rispondi SENZA\nweb. {urls[0]}", events), [])
        self.assertEqual(net.allowed_urls(f"Do not browse. {urls[0]}", events), [])
        self.assertEqual(net.allowed_urls(f"La mia password è privata. {urls[0]}", events), [])

    def test_blocks_internal_domains_addresses_credentials_and_encoded_private_values(self):
        blocked = (
            "http://example.org",
            "https://example.org:8443/data",
            "https://alice:secret@example.org/data",
            "https://127.0.0.1/data",
            "https://192.168.10.1/data",
            "https://93.184.215.14/data",
            "https://[::1]/data",
            "https://router.home.arpa/data",
            "https://gateway.intranet/data",
            "https://router.local/data",
            "https://protected.example.org/data",
            "https://chat.protected.example.org/data",
            "https://router.example.net/data",
            "https://example.org/data?X-Amz-Signature=hidden",
            "https://example.org/data?%2574oken=hidden",
            "https://example.org/data?format=json%3Bsig%3Dtoken",
            "https://example.org/data?value=person%40example.org",
            "https://example.org/data?origin=192%2e168%2e1%2e1",
            "https://example.org/users/%2570rivate/records.json",
            "https://example.org/%2Eenv.local",
        )
        data = "https://data.example.org/measurements.json?region=IT&date=2026-12-27"
        with patch.dict("os.environ", {"CHAT_ROUTER_ORIGIN": "https://router.example.net/"}):
            self.assertEqual(net.allowed_urls(" ".join((*blocked, data)), []), [data])
            for url in blocked:
                with self.subTest(url=url):
                    result = {"kind": "result", "full": True, "url": url}
                    self.assertEqual(net.allowed_urls("Dati pubblici", [result]), [])


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


class ReaderTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.urls = [f"https://data.example.org/input/{i}?format=csv" for i in range(6)]
        self.requests = []
        self.options = []
        self.emit = AsyncMock()
        self.real_client = httpx.AsyncClient
        self.resolve = AsyncMock(return_value="93.184.215.14")
        self.resolve_patch = patch.object(net, "_pinned_address", self.resolve)
        self.resolve_patch.start()
        self.addCleanup(self.resolve_patch.stop)
        self.reader = net.Reader(self.urls, self.emit)

    def transport(self, responses):
        iterator = iter(responses)

        async def handler(request):
            self.requests.append(request)
            return next(iterator)

        def client(**kwargs):
            self.options.append(kwargs)
            return self.real_client(transport=httpx.MockTransport(handler), **kwargs)

        return patch.object(net.httpx, "AsyncClient", side_effect=client)

    async def test_pins_get_and_emits_only_the_approved_url(self):
        csv = b"year,value\n2026,1\n"
        payload = b'{"year": 2026}'
        responses = [httpx.Response(200, headers={"Content-Type": "text/csv", "Set-Cookie": "sid=fixture"},
                                    stream=Chunks([csv])),
                     httpx.Response(200, headers={"Content-Type": "application/json"}, stream=Chunks([payload]))]
        with self.transport(responses):
            self.assertEqual(await asyncio.gather(self.reader.get(1), self.reader.get(1)), [csv, csv])
            self.assertEqual(await self.reader.get(2), payload)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.resolve.await_count, 2)
        self.assertEqual(self.emit.await_count, 2)
        self.assertEqual(self.emit.await_args_list[0].args, ({"kind": "workspace", "action": "fetch",
            "label": "Risorsa letta · data.example.org", "url": self.urls[0]},))
        for index, req in enumerate(self.requests):
            self.assertEqual(req.method, "GET")
            self.assertEqual(str(req.url), f"https://93.184.215.14/input/{index}?format=csv")
            self.assertEqual(req.content, b"")
            self.assertEqual(req.headers["host"], "data.example.org")
            self.assertEqual(req.extensions["sni_hostname"], "data.example.org")
            self.assertEqual(req.headers["accept-encoding"], "identity")
            self.assertTrue({"cookie", "authorization", "referer", "proxy-authorization"}.isdisjoint(req.headers))
            self.assertIs(self.options[index]["trust_env"], False)
            self.assertIs(self.options[index]["follow_redirects"], False)

    async def test_guest_ids_cannot_select_another_resource(self):
        for index in (0, 7, -1, True, 1.0, "1", self.urls[0]):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "Risorsa web non disponibile"):
                await self.reader.get(index)
        unsafe = net.Reader(["https://protected.example.org/admin"], self.emit)
        with self.assertRaisesRegex(ValueError, "Risorsa web non disponibile"):
            await unsafe.get(1)
        self.resolve.assert_not_called()
        self.emit.assert_not_called()

    async def test_rejects_mixed_public_and_internal_dns_answers(self):
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.215.14", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.1", 443)),
        ]
        loop = asyncio.get_running_loop()
        with patch.object(net, "_pinned_address", _pinned_address), \
                patch.object(loop, "getaddrinfo", new=AsyncMock(return_value=records)) as dns, self.transport([]):
            with self.assertRaisesRegex(ValueError, "Risorsa web non disponibile"):
                await self.reader.get(1)
        self.assertEqual(dns.await_args.args, ("data.example.org.", 443))
        self.assertEqual(self.requests, [])
        self.emit.assert_not_called()

    async def test_rejects_redirect_encoded_or_oversized_content_and_caps_failed_attempts(self):
        responses = [
            httpx.Response(302, headers={"Location": "https://example.org/different"}, stream=Chunks([])),
            httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=Chunks([b"xyz"])),
            httpx.Response(200, headers={"Content-Length": str(net.MAX_FILE_BYTES + 1)}, stream=Chunks([])),
            httpx.Response(401, stream=Chunks([b"credentials required"])),
        ]
        with self.transport(responses):
            for index in range(1, 5):
                with self.assertRaisesRegex(ValueError, "Risorsa web non disponibile"):
                    await self.reader.get(index)
            with self.assertRaisesRegex(ValueError, "Limite di download"):
                await self.reader.get(5)
        self.assertEqual(len(self.requests), 4)
        self.emit.assert_not_called()

    async def test_exact_file_and_aggregate_limits_allow_cached_reads(self):
        data = b"a" * net.MAX_FILE_BYTES
        responses = [httpx.Response(200, stream=Chunks([data])), httpx.Response(200, stream=Chunks([data]))]
        with self.transport(responses):
            self.assertEqual(await self.reader.get(1), data)
            self.assertEqual(await self.reader.get(2), data)
            self.assertEqual(await self.reader.get(1), data)
            with self.assertRaisesRegex(ValueError, "Limite di download"):
                await self.reader.get(3)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.emit.await_count, 2)

    async def test_failed_stream_consumes_budget_and_never_emits_or_returns_partial_body(self):
        with patch.multiple(net, MAX_FILE_BYTES=6, MAX_TOTAL_BYTES=12):
            reader = net.Reader(self.urls, self.emit)
            responses = [httpx.Response(200, stream=Chunks([b"abcde", b"zz"])),
                         httpx.Response(200, stream=Chunks([b"12345"]))]
            with self.transport(responses):
                with self.assertRaisesRegex(ValueError, "Risorsa web non disponibile"):
                    await reader.get(1)
                self.assertEqual(await reader.get(2), b"12345")
                with self.assertRaisesRegex(ValueError, "Limite di download"):
                    await reader.get(3)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.emit.await_count, 1)

    async def test_dns_deadline_and_transport_error_are_generic(self):
        self.resolve.side_effect = OSError("fixture private details")
        with self.assertRaises(ValueError) as raised:
            await self.reader.get(1)
        self.assertEqual(str(raised.exception), "Risorsa web non disponibile per lo spazio di lavoro.")

        async def never_resolves(_):
            await asyncio.Future()

        self.resolve.side_effect = never_resolves
        with patch.object(net, "DOWNLOAD_TIMEOUT", 0.01):
            with self.assertRaisesRegex(ValueError, "Risorsa web non disponibile"):
                await self.reader.get(2)
        self.emit.assert_not_called()

    async def test_reader_caches_are_independent(self):
        reader = net.Reader(self.urls, self.emit)
        responses = [httpx.Response(200, stream=Chunks([b"first"])), httpx.Response(200, stream=Chunks([b"second"]))]
        with self.transport(responses):
            self.assertEqual(await self.reader.get(1), b"first")
            self.assertEqual(await reader.get(1), b"second")


if __name__ == "__main__":
    unittest.main()
