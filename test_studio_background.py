"""ASGI disconnects and database races with a synthetic metered model stream."""
import asyncio
import json
from pathlib import Path
from threading import Event
import time
import unittest
from unittest.mock import patch

import httpx

import gateway as g
from public_login import PublicLogin, SESSION, digest
import studio_api as studio
import studio_tools
import test_studio


class MeteredStream(httpx.AsyncByteStream):
    def __init__(self, _):
        self.open = asyncio.Event()
        self.resume = asyncio.Event()
        self.eof = asyncio.Event()
        self.closed = asyncio.Event()

    async def __aiter__(self):
        yield b'data: {"choices":[{"delta":{"content":"prima parte"}}]}\n\n'
        self.open.set()
        await self.resume.wait()
        yield b'data: {"choices":[{"delta":{"content":" e seconda parte"}}]}\n\n'
        yield b'data: [DONE]\n\n'
        await asyncio.sleep(0)
        self.eof.set()

    async def aclose(self):
        self.closed.set()


class StudioBackgroundTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_studio.StudioTest.asyncSetUp
    api = test_studio.StudioTest.api
    ask = test_studio.StudioTest.ask
    new = test_studio.StudioTest.new
    upstream = test_studio.StudioTest.upstream

    async def post(self, path, request_id, *, files=None, headers=None, broken_write=False, partial=False):
        req = self.ui.build_request("POST", f"/chat-api/{path}/send",
                                    headers={"Cookie": "strata_session=" + self.cookies[1],
                                             "Origin": "http://test", "X-Strata-Chat": "1", **(headers or {})},
                                    files={"text": (None, "Una domanda"), "request_id": (None, request_id),
                                           **(files or {})})
        body = await req.aread()
        incoming, outgoing = asyncio.Queue(), []
        incoming.put_nowait({"type": "http.request", "more_body": partial,
                             "body": body[:-30] if partial else body})
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "method": "POST",
                 "path": req.url.path, "root_path": "", "query_string": b"", "scheme": "http",
                 "server": ("test", 80), "client": ("127.0.0.1", 1234),
                 "headers": [(key.lower(), value) for key, value in req.headers.raw]}

        async def send(message):
            if broken_write and message["type"] == "http.response.body":
                raise BrokenPipeError()
            outgoing.append(message)

        return asyncio.create_task(g.web(scope, incoming.get, send)), incoming, outgoing

    async def saved(self, path, matches):
        async with asyncio.timeout(4):
            while True:
                messages = (await self.api(path)).json()["messages"]
                if messages and matches(messages[-1]):
                    return messages[-1]
                await asyncio.sleep(.025)

    async def test_disconnect_and_failed_write_detach_but_preserve_checkpoints_and_metering(self):
        for broken_write in (False, True):
            with self.subTest(broken_write=broken_write), patch.object(test_studio, "Stream", MeteredStream):
                self.ready.clear()
                path = await self.new()
                request_id = f"transport-{int(broken_write)}"
                task, incoming, outgoing = await self.post(path, request_id, broken_write=broken_write)
                await asyncio.wait_for(self.ready.wait(), 3)
                await asyncio.wait_for(self.stream.open.wait(), 3)
                if not broken_write:
                    incoming.put_nowait({"type": "http.disconnect"})
                await asyncio.wait_for(task, 3)
                self.assertEqual(outgoing[0]["status"], 200)
                self.assertFalse(self.stream.closed.is_set())
                partial = await self.saved(path, lambda reply: reply["content"] == "prima parte")
                self.assertEqual((partial["status"], partial["request_id"]), ("streaming", request_id))
                self.assertEqual((await self.ask(path, request_id=request_id)).status_code, 409)
                self.assertEqual((await self.api(path, uid=2)).status_code, 404)
                self.stream.resume.set()
                complete = await self.saved(path, lambda reply: reply["status"] == "done")
                self.assertEqual((complete["content"], complete["request_id"]), ("prima parte e seconda parte", request_id))
                self.assertTrue(self.stream.eof.is_set())
                self.assertTrue(self.stream.closed.is_set())
        self.assertEqual(len(self.sent), 2)

    async def test_request_cancellation_after_commit_keeps_uploaded_file_alive(self):
        path = await self.new()
        committed, resume = Event(), Event()
        original_begin = studio.Store.begin

        def begin(db, *args):
            result = original_begin(db, *args)
            committed.set()
            if not resume.wait(5):
                raise AssertionError("Test did not release acceptance")
            return result

        async def extract(ext, data):
            self.assertEqual((ext, data), ("txt", b"allegato privato"))
            return {"text": data.decode(), "clipped": False}

        with patch.object(studio.Store, "begin", begin), patch.object(studio_tools, "_parse", side_effect=extract):
            try:
                task, _, outgoing = await self.post(path, "cancelled-submit",
                                                     files={"files": ("allegato.txt", b"allegato privato")})
                self.assertTrue(await asyncio.to_thread(committed.wait, 3))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertEqual(outgoing, [])
                preflight = await self.saved(path, lambda reply: reply["request_id"] == "cancelled-submit")
                self.assertEqual(preflight["status"], "streaming")
            finally:
                resume.set()
            result = await self.saved(path, lambda reply: reply["status"] != "streaming")
        self.assertEqual(result["status"], "done")
        self.assertEqual(len(self.sent), 1)
        self.assertIn("allegato privato", self.sent[0][1]["messages"][0]["content"])

    async def test_disconnect_during_upload_does_not_create_turn(self):
        path = await self.new()
        task, incoming, outgoing = await self.post(path, "partial-upload", partial=True,
                                                    files={"files": ("allegato.txt", b"upload incompleto")})
        incoming.put_nowait({"type": "http.disconnect"})
        await asyncio.wait_for(task, 3)
        self.assertEqual(outgoing[0]["status"], 413)
        self.assertEqual((await self.api(path)).json()["messages"], [])
        self.assertEqual(self.sent, [])

    async def test_cross_worker_stop_wins_if_committed_before_final_checkpoint(self):
        path = await self.new()
        finishing, resume = Event(), Event()
        original_finish = studio.Store.finish

        def finish(db, *args):
            finishing.set()
            if not resume.wait(5):
                raise AssertionError("Test did not release final checkpoint")
            return original_finish(db, *args)

        with patch.object(studio.Store, "finish", finish):
            pending = asyncio.create_task(self.ask(path, request_id="stopped-before-save"))
            try:
                self.assertTrue(await asyncio.to_thread(finishing.wait, 3))
                self.assertTrue(self.stream.closed.is_set())
                other = studio.Store(Path(self.db))
                self.assertIsNotNone(other.stop((1, path.split("/")[-1])))
            finally:
                resume.set()
            result = await asyncio.wait_for(pending, 3)
        self.assertEqual(json.loads(result.text.splitlines()[-1])["status"], "stopped")
        self.assertEqual((await self.api(path)).json()["messages"][-1]["status"], "stopped")

    async def test_public_session_revocation_stops_detached_upstream(self):
        path = await self.new()
        login = PublicLogin("http://router.test", "http://test", "127.0.0.1", "private-edge")
        headers = {"Cookie": f"{SESSION}=sample-session", "X-Active-Chat-Edge": "private-edge"}
        login.sessions[digest("sample-session")] = (time.monotonic() + 60, self.cookies[1])
        with patch.object(g, "PUBLIC_LOGIN", login), patch.object(studio, "SESSION_CHECK_INTERVAL", .05), \
                patch.object(test_studio, "Stream", MeteredStream):
            task, incoming, outgoing = await self.post(path, "public-session", headers=headers)
            await asyncio.wait_for(self.ready.wait(), 3)
            await asyncio.wait_for(self.stream.open.wait(), 3)
            incoming.put_nowait({"type": "http.disconnect"})
            await asyncio.wait_for(task, 3)
            self.assertEqual(outgoing[0]["status"], 200)
            self.assertFalse(self.stream.closed.is_set())
            login.sessions.pop(digest("sample-session"))
            await asyncio.wait_for(self.stream.closed.wait(), 3)
        reply = await self.saved(path, lambda reply: reply["status"] == "error")
        self.assertEqual(reply["error"], "Sessione scaduta. Accedi di nuovo.")
        self.assertFalse(self.stream.eof.is_set())
