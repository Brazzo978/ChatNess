import asyncio
from email.utils import formatdate
from io import BytesIO
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import studio_webcache as cache


URL = "https://docs.example.com/guides/cache.html"
SOCKET = "/run/strata-webcache/cache.sock"
BODY = b"<article>Public page.\nSecond line.</article>"
HEADERS = {"Content-Type": "text/html", "Cache-Control": "public, max-age=120"}


class ReaderCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, {cache.SOCKET_ENV: SOCKET})
        env.start()
        self.addCleanup(env.stop)

    async def put(self, url=URL, **overrides):
        response = dict(status_code=200, headers=HEADERS, body=BODY,
                        charset="utf-8", complete=True)
        return await cache.put(url, **(response | overrides))

    async def test_round_trip_with_resp_peer(self):
        values = {}
        commands = []
        writers = []

        async def open_peer(path, *, limit):
            self.assertEqual(path, SOCKET)
            reader = asyncio.StreamReader(limit=limit)
            writer = Mock()
            writers.append(writer)
            writer.drain = AsyncMock()

            def receive(request):
                frame = BytesIO(request)
                count = int(frame.readline()[1:])
                parts = []
                for _ in range(count):
                    size = int(frame.readline()[1:])
                    parts.append(frame.read(size))
                    self.assertEqual(frame.read(2), b"\r\n")
                self.assertEqual(frame.read(), b"")
                commands.append(parts)
                if parts[0] == b"GET":
                    value = values.get(parts[1])
                    if value is None:
                        reader.feed_data(b"$-1\r\n")
                    else:
                        reader.feed_data(b"$%d\r\n%s\r\n" % (len(value), value))
                else:
                    self.assertEqual(parts[0], b"SET")
                    self.assertEqual(parts[3:], [b"EX", b"120"])
                    values[parts[1]] = parts[2]
                    reader.feed_data(b"+OK\r\n")

            writer.write.side_effect = receive
            return reader, writer

        with patch.object(asyncio, "open_unix_connection", open_peer, create=True):
            self.assertIsNone(await cache.get(URL))
            self.assertTrue(await self.put())
            self.assertEqual(await cache.get(URL), (BODY, "utf-8"))

        self.assertEqual(len(commands), 3)
        self.assertRegex(commands[0][1].decode("ascii"), r"^strata:web:v1:[0-9a-f]{64}$")
        self.assertNotIn(URL, repr(commands))
        for writer in writers:
            writer.transport.abort.assert_called_once()

    async def test_bypass_ineligible_urls_and_when_disabled(self):
        blocked = [
            "http://docs.example.com/article",
            "https://docs.example.com/search/results",
            "https://docs.example.com/a?query=pasta",
            "https://docs.example.com/a#session",
            "https://docs.example.com/a%2ftoken",
            "https://docs.example.com/a/account/login",
            "https://docs.example.com/sharing/VIW4ESM0Me2fhnDadQYT0rMPDV_Q",
            "https://docs.example.com/a/00112233445566778899",
            "https://docs.example.com/a/123e4567-e89b-12d3-a456-426614174000",
            "https://docs.example.com/a/PasswordReset",
            "https://docs.example.com/../article",
            "https://user:pass@docs.example.com/a",
            "https://auth.example.com/a",
            "https://docs.example.com:8443/a",
            "https://192.0.2.1/a",
            "https://docs.example.internal/a",
        ]
        with patch.object(cache, "_exchange", new_callable=AsyncMock) as exchange:
            for url in blocked:
                with self.subTest(url=url):
                    self.assertIsNone(await cache.get(url))
                    self.assertFalse(await self.put(url))
            with patch.dict(os.environ, {cache.SOCKET_ENV: ""}):
                self.assertIsNone(await cache.get(URL))
                self.assertFalse(await self.put())
            exchange.assert_not_awaited()

    async def test_bypass_ineligible_responses(self):
        blocked_headers = [
            {"Set-Cookie": "quoted=synthetic"},
            {"Set-Cookie2": ""},
            {"Cookie": "synthetic"},
            {"Cache-Control": "public, private, max-age=60"},
            {"Cache-Control": 'public, max-age=60, no-cache="Set-Cookie"'},
            {"Cache-Control": "public, max-age=60, no-store"},
            {"Cache-Control": "public, no-store, s-maxage=500"},
            {"Cache-Control": "max-age=120"},
            {"Cache-Control": "public, max-age=60, max-age=300"},
            {"Cache-Control": "public, max-age=0"},
            {"Cache-Control": "public, max-age=bad"},
            {"Cache-Control": "public, max-age=60, s-maxage"},
            {"Pragma": "NO-CACHE"},
            {"Vary": "Accept-Encoding, Cookie"},
            {"Vary": "*"},
            {"Content-Range": "bytes 0-5/6"},
            {"Content-Type": "application/pdf"},
            {"Content-Encoding": "gzip"},
            {"Content-Length": "2"},
            {"Age": "123"},
            {"Location": "https://example.com/elsewhere"},
        ]
        blocked_entries = [
            {"status_code": 302}, {"status_code": 206}, {"status_code": 403},
            {"complete": False}, {"body": b""}, {"body": b"x" * (cache.MAX_BODY + 1)},
            {"body": b"\x00"}, {"body": b"\xff"}, {"charset": "unregistered"},
        ]
        with patch.object(cache, "_exchange", new_callable=AsyncMock) as exchange:
            for headers in blocked_headers:
                with self.subTest(headers=headers):
                    self.assertFalse(await self.put(headers=HEADERS | headers))
            for entry in blocked_entries:
                with self.subTest(entry_keys=tuple(entry)):
                    self.assertFalse(await self.put(**entry))
            exchange.assert_not_awaited()

    async def test_shared_directives_age_expires_and_ttl_limit(self):
        now = 1760000000
        cases = [
            ({"Cache-Control": 'public, max-age="10000"'}, 900),
            ({"Cache-Control": "s-maxage=90, max-age=15", "Age": "10",
              "Date": formatdate(now - 20, usegmt=True)}, 70),
            ({"Cache-Control": "public", "Date": formatdate(now - 60, usegmt=True),
              "Expires": formatdate(now + 30, usegmt=True)}, 30),
            ({"Cache-Control": "public, max-age=60", "Age": "10",
              "Vary": "Accept, Accept-Encoding, User-Agent"}, 50),
            ({"Cache-Control": "public"}, 300),
        ]
        with patch.object(cache.time, "time", return_value=now), \
                patch.object(cache, "_exchange", new_callable=AsyncMock, return_value=b"OK") as exchange:
            for headers, ttl in cases:
                with self.subTest(headers=headers):
                    self.assertTrue(await self.put(headers=HEADERS | headers))
                    self.assertEqual(exchange.await_args.args[-2:], (b"EX", str(ttl).encode("ascii")))

    async def test_failure_falls_back_and_malformed_replies_are_misses(self):
        unavailable = AsyncMock(side_effect=FileNotFoundError)
        with patch.object(asyncio, "open_unix_connection", unavailable, create=True):
            self.assertIsNone(await cache.get(URL))
            self.assertFalse(await self.put())
        for reply in [b"$999999\r\n", b"-ERR example\r\n", b"$4\r\ntextxx",
                      b"$10\r\ntruncated", b"X" * 75 + b"\r\n"]:
            reader = asyncio.StreamReader(limit=64)
            reader.feed_data(reply)
            reader.feed_eof()
            writer = Mock()
            writer.drain = AsyncMock()
            with patch.object(asyncio, "open_unix_connection",
                              AsyncMock(return_value=(reader, writer)), create=True):
                with self.subTest(reply=reply):
                    self.assertIsNone(await cache.get(URL))
                    writer.transport.abort.assert_called_once()

    async def test_timeout_aborts_open_connection(self):
        reader = asyncio.StreamReader()
        writer = Mock()
        writer.drain = AsyncMock()
        with patch.object(asyncio, "open_unix_connection",
                          AsyncMock(return_value=(reader, writer)), create=True):
            self.assertIsNone(await asyncio.wait_for(cache.get(URL), timeout=0.5))
        writer.transport.abort.assert_called_once()


if __name__ == "__main__":
    unittest.main()
