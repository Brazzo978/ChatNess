"""Synthetic API tests. All upstream URLs are intercepted, including the model."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
import jwt

import gateway as g
import studio_api as studio
import studio_tools
from public_login import PublicLogin


class Stream(httpx.AsyncByteStream):
    def __init__(self, mode):
        self.mode = mode
        self.open = asyncio.Event()
        self.closed = asyncio.Event()
        self.eof = asyncio.Event()

    async def __aiter__(self):
        yield b': ping\n\ndata: {"choices":[{"delta":{"reasoning_content":"in corso"}}]}\n\n'
        yield b'data: {"choices":[{"delta":{"content":"ris'
        yield b'posta"}}]}\n\n'
        self.open.set()
        if self.mode == "hold":
            await asyncio.Event().wait()
        elif self.mode == "interrupt":
            yield b'data: {"error":{"code":"model_steered","message":"hidden"}}\n\n'
        elif self.mode == "normal":
            yield b'data: [DONE]\n\n'
            await asyncio.sleep(0)
            yield b': end\n\n'
            self.eof.set()

    async def aclose(self):
        self.closed.set()


class StudioTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = str(Path(tmp.name) / "chat.sqlite")
        env = patch.dict(os.environ, STUDIO_DB=self.db, STUDIO_PREVIEW="1", CHAT_PROVISION_SECRET="fake-p",
                         CHAT_CONNECTION_KEY="fake-c", CHAT_IDENTITY_SECRET="synthetic-unit-secret-at-least-32-bytes",
                         CHAT_EFFORT_PROFILES="resident")
        env.start()
        self.addCleanup(env.stop)
        self.cookies = {1: "A" * 24, 2: "B" * 24}
        self.sent = []
        self.ready = asyncio.Event()
        self.mode = "normal"
        self.state = {"active_profile": "resident", "profiles": [{"id": "resident", "max_parallel": 1}],
                      "state": "idle", "backend": {"ready": True, "active_profile": "resident", "parallel": 4},
                      "scheduling": {"active_users": [], "queue": []}, "current_requests": 1}
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.upstream))
        self.addAsyncCleanup(client.aclose)
        scoped = patch.multiple(g, http=client, PUBLIC_LOGIN=None, create=True)
        scoped.start()
        self.addCleanup(scoped.stop)
        self.ui = httpx.AsyncClient(transport=httpx.ASGITransport(app=g.web), base_url="http://test")
        self.addAsyncCleanup(self.ui.aclose)
        self.addAsyncCleanup(studio.shutdown)

    async def upstream(self, req):
        path = req.url.path
        if path == "/api/auth/me":
            cookie = req.headers.get("cookie")
            for uid, value in self.cookies.items():
                if cookie == "strata_session=" + value:
                    return httpx.Response(200, json={"user": {"user_id": uid, "username": "demo" + str(uid),
                        "role": "admin" if uid == 2 else "user", "private": "do-not-export"}})
            return httpx.Response(401)
        if path == "/api/status":
            return httpx.Response(200, json=self.state)
        if path == "/internal/provision":
            self.assertEqual(req.headers["authorization"], "Bearer fake-p")
            self.assertIn("strata_session", req.headers["cookie"])
            return httpx.Response(204)
        if path == "/v1/chat/completions":
            self.assertNotIn("cookie", req.headers)
            self.assertEqual(req.headers["authorization"], "Bearer fake-c")
            claims = jwt.decode(req.headers[g.LOCAL_HEADER], os.environ["CHAT_IDENTITY_SECRET"], algorithms=["HS256"])
            self.sent.append((claims["email"], json.loads(req.content)))
            self.stream = Stream(self.mode)
            self.ready.set()
            return httpx.Response(200, stream=self.stream)
        raise AssertionError(path)

    async def api(self, path="chats", method="GET", uid=1, **kw):
        headers = {"cookie": "strata_session=" + self.cookies[uid], "X-Strata-Chat": "1",
                   "X-Strata-User": str(uid), "Origin": "http://test", **kw.pop("headers", {})}
        return await self.ui.request(method, "/chat-api/" + path, headers=headers, **kw)

    async def new(self):
        return "chats/" + (await self.api(method="POST")).json()["id"]

    async def ask(self, path, text="Domanda", **kwargs):
        return await self.api(path + "/send", "POST", files={"text": (None, text), **{k: (None, v) for k, v in kwargs.items()}})

    async def test_success_waits_for_http_eof_after_done_for_metering(self):
        path = await self.new()
        result = await self.ask(path)
        self.assertEqual(json.loads(result.text.splitlines()[-1])["status"], "done")
        self.assertTrue(self.stream.eof.is_set())
        self.assertTrue(self.stream.closed.is_set())

    async def test_history_retry_edit_isolation_and_delete(self):
        path = await self.new()
        self.assertNotIn("do-not-export", (await self.api("me")).text)
        sent = await self.ask(path, effort="high", request_id="unique-request")
        events = [json.loads(v) for v in sent.text.splitlines()]
        self.assertEqual([x["type"] for x in events], ["reasoning", "delta", "done"])
        self.assertNotIn("fake-", sent.text)
        self.assertEqual(self.sent[0][0], "router-1@active-chat.invalid")
        self.assertEqual(self.sent[0][1]["reasoning_effort"], "xhigh")
        self.assertEqual((await self.ask(path, request_id="unique-request")).status_code, 409)
        self.assertEqual((await self.api(path, uid=2)).status_code, 404)
        self.assertEqual((await self.api(uid=2)).json()["chats"], [])
        for verb in ("PATCH", "DELETE"):
            self.assertEqual((await self.api(path, verb, uid=2, json={"title": "no"})).status_code, 404)
        self.assertEqual((await self.api(path + "/stop", "POST", uid=2)).status_code, 404)
        self.assertEqual((await self.api(path, "PATCH", json={"title": "Prova"})).status_code, 200)
        await self.ask(path, text="Seconda")
        await self.ask(path, mode="retry", text="ignored")
        self.assertEqual([m["content"] for m in self.sent[-1][1]["messages"]], ["Domanda", "risposta", "Seconda"])
        await self.ask(path, mode="edit", text="Corretta")
        chat = (await self.api(path)).json()
        self.assertEqual(chat["title"], "Prova")
        self.assertEqual(chat["messages"][-2]["content"], "Corretta")
        self.assertEqual(len(chat["messages"]), 4)
        self.assertEqual((await self.api(path, "DELETE")).status_code, 200)
        self.assertEqual((await self.api(path)).status_code, 404)

    async def test_stop_reload_and_disconnect_release(self):
        path = await self.new()
        self.mode = "hold"
        pending = asyncio.create_task(self.ask(path))
        await asyncio.wait_for(self.ready.wait(), 3)
        await asyncio.wait_for(self.stream.open.wait(), 3)
        await asyncio.sleep(.40)
        reply = (await self.api(path)).json()["messages"][-1]
        self.assertEqual((reply["status"], reply["content"]), ("streaming", "risposta"))
        self.assertEqual((await self.ask(path)).status_code, 409)
        self.assertEqual((await self.api(path, "DELETE")).status_code, 409)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual((await self.api(path + "/stop", "POST")).status_code, 200)
        self.assertTrue(self.stream.closed.is_set())
        self.assertIn('"status":"stopped"', (await asyncio.wait_for(pending, 2)).text)
        self.assertEqual((await self.api(path)).json()["messages"][-1]["status"], "stopped")
        self.mode = "normal"
        self.assertIn('"status":"done"', (await self.ask(path, mode="retry")).text)

    async def test_origin_login_model_and_errors(self):
        self.assertEqual((await self.ui.get("/chat-api/me")).status_code, 401)
        self.assertEqual((await self.api(headers={"X-Strata-User": "2"})).status_code, 401)
        self.assertEqual((await self.api(method="POST", headers={"Origin": "http://other"})).status_code, 403)
        self.assertEqual((await self.api(method="POST", headers={"X-Strata-Chat": ""})).status_code, 403)
        path = await self.new()
        self.state["state"] = "maintenance"
        self.assertEqual((await self.ask(path)).status_code, 503)
        self.state["state"] = "idle"
        self.state["profiles"][0]["max_parallel"] = 0
        self.assertEqual((await self.ask(path)).status_code, 403)
        self.assertEqual(self.sent, [])
        self.state["profiles"][0]["max_parallel"] = 1
        self.state["current_requests"] = 4
        self.assertEqual((await self.api("me")).json()["model"]["free"], 0)
        self.mode = "interrupt"
        answer = await self.ask(path)
        self.assertIn('"kind":"queue"', answer.text)
        self.assertIn("amministratore", answer.text)
        self.assertNotIn("hidden", answer.text)
        self.mode = "truncated"
        self.assertIn('"status":"error"', (await self.ask(path)).text)
        with patch.object(studio_tools, "prepare", side_effect=ValueError("Errore di ricerca")):
            answer = await self.ask(path, web="1")
            self.assertIn("Errore di ricerca", answer.text)
            self.assertEqual(len(self.sent), 2)

    async def test_public_edge_sso_landing_and_expiry(self):
        login = PublicLogin("https://router.test", "https://chat.test", "127.0.0.1", "fake-edge")
        headers = {"x-active-chat-edge": "fake-edge"}
        with patch.object(g, "PUBLIC_LOGIN", login):
            self.assertEqual((await self.ui.get("https://chat.test/chat/")).status_code, 404)
            start = await self.ui.get("https://chat.test/", headers=headers)
            self.assertEqual(start.status_code, 303)
            claim = await self.ui.get(start.headers["location"], headers={**headers, "cookie": "strata_session=" + self.cookies[1]})
            exchange = await self.ui.get(claim.headers["location"], headers=headers)
            self.assertEqual(exchange.headers["location"], "/")
            landing = await self.ui.get("https://chat.test/", headers=headers, follow_redirects=True)
            self.assertEqual(landing.status_code, 200)
            self.assertIn("ChatNess", landing.text)
            self.assertIn("no-store", landing.headers["cache-control"])
            self.assertEqual((await self.ui.get("https://chat.test/chat-api/me", headers=headers)).status_code, 200)
            self.cookies.pop(1)
            self.assertEqual((await self.ui.get("https://chat.test/chat-api/me", headers=headers)).status_code, 401)


    async def test_attachment_retry_context_and_hidden_fields(self):
        path = await self.new()
        calls = []

        async def extract(ext, data):
            calls.append(ext)
            return {"text": data.decode(), "clipped": False}

        with patch.object(studio_tools, "_parse", side_effect=extract):
            reply = await self.api(path + "/send", "POST",
                                   files={"text": (None, "leggi"), "files": ("test.txt", b"private-text")})
            self.assertIn('"status":"done"', reply.text)
            self.assertIn('"kind":"file"', reply.text)
            self.assertIn("private-text", self.sent[-1][1]["messages"][0]["content"])
            self.assertNotIn("private-text", (await self.api(path)).text)
            await self.ask(path, mode="retry")
            self.assertIn("private-text", self.sent[-1][1]["messages"][0]["content"])
            self.assertEqual(calls, ["txt"])
            await self.ask(path, mode="edit", text="solo prompt")
            self.assertEqual(self.sent[-1][1]["messages"], [{"role": "user", "content": "solo prompt"}])

    async def test_disconnect_before_model_headers_cancels_pending_router_request(self):
        waiting, cancelled, gone = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def upstream(req):
            waiting.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        class Browser:
            async def receive(self):
                await gone.wait()
                return {"type": "http.disconnect"}

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            with patch.object(g, "http", client):
                task = asyncio.create_task(g.send_while_connected(Browser(), httpx.Request("POST", "http://router")))
                await asyncio.wait_for(waiting.wait(), 2)
                gone.set()
                self.assertIsNone(await asyncio.wait_for(task, 2))
                self.assertTrue(cancelled.is_set())

    async def test_cross_worker_stop_and_stale_recovery(self):
        path = await self.new()
        self.mode = "hold"
        pending = asyncio.create_task(self.ask(path))
        await asyncio.wait_for(self.ready.wait(), 3)
        key = (1, path.split("/")[-1])
        other = studio.Store(Path(self.db))
        other.chats(key, "stop")
        self.assertIn('"status":"stopped"', (await asyncio.wait_for(pending, 2)).text)
        self.assertTrue(self.stream.closed.is_set())
        reply = {"role": "assistant", "status": "streaming", "content": "partial"}
        other.begin(key, "stale", "unique-key", "send", "domanda", [], reply)
        with other.connect(write=True) as db:
            db.execute("UPDATE turns SET beat=0 WHERE token='stale'")
        result = await self.api(path)
        self.assertEqual(result.json()["messages"][-1]["status"], "error")
        self.mode = "normal"
        self.assertIn('"status":"done"', (await self.ask(path, mode="retry")).text)
