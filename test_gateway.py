import json
import os
from pathlib import Path
import tempfile
import time
import unittest

import httpx
import jwt

import gateway


class EventStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"data: [DONE]\n\n"


class GatewayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.key = "sk-strata-demo_account1_preview"
        (Path(self.temp.name)/"router-key-1").write_text(self.key)
        os.environ.update(CREDENTIALS_DIRECTORY=self.temp.name, CHAT_CONNECTION_KEY="connection-test",
                          CHAT_IDENTITY_SECRET="unit-test-identity-secret-32-bytes-minimum")
        self.state = {"active_profile":"test-qwen","state":"idle","current_requests":0,
                      "backend":{"active_profile":"test-qwen","ready":True,"parallel":2},
                      "scheduling":{"queue":[],"active_users":[]},
                      "profiles":[{"id":"test-qwen","name":"Test Qwen","max_parallel":2}]}
        self.guard_status = 404
        self.calls = []
        gateway.http = httpx.AsyncClient(transport=httpx.MockTransport(self.upstream))
        self.addAsyncCleanup(gateway.http.aclose)
        self.cli = httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.model),base_url="http://model")
        self.addAsyncCleanup(self.cli.aclose)

    def upstream(self, req):
        self.calls.append((req.method,req.url.path))
        assert req.headers["authorization"] == "Bearer "+self.key
        if req.url.path == "/api/auth/me":
            return httpx.Response(200,json={"user":{"user_id":1}})
        if req.url.path == "/api/status":
            return httpx.Response(200,json=self.state)
        if req.url.path == "/api/active-chat":
            return httpx.Response(self.guard_status,json={"active_only":1,"ready":True,"allowed":True,
                                                          "active_profile":"test-qwen","state":"idle"})
        if req.url.path == "/v1/chat/completions":
            assert req.headers["x-strata-active-only"] == "1"
            assert json.loads(req.content)["model"] == "test-qwen"
            return httpx.Response(200,headers={"content-type":"text/event-stream"},stream=EventStream())
        raise AssertionError(f"Unexpected upstream operation: {req.url.path}")

    async def ask(self,user=1,signed=True):
        token = jwt.encode({"iss":"open-webui","sub":"test-"+str(user),"iat":int(time.time()),"exp":int(time.time()+60),
                            "email":f"router-{user}@active-chat.invalid"},
                           os.environ["CHAT_IDENTITY_SECRET"] if signed else "invalid-test-signature-32-bytes++",algorithm="HS256")
        return await self.cli.post("/v1/chat/completions",
            headers={"Authorization":"Bearer connection-test","X-OpenWebUI-User-Jwt":token},
            json={"model":"router-attivo","messages":[],"stream":True})

    async def test_old_router_rejected_before_chat_call(self):
        response = await self.ask()
        self.assertEqual(response.json()["error"]["code"], "preview_guard_pending")
        self.assertNotIn(("POST","/v1/chat/completions"),self.calls)

    async def test_live_maintenance_blocks_and_capacity_is_decided_by_router(self):
        self.state["state"] = "maintenance"
        self.assertEqual((await self.ask()).status_code,503)
        self.assertNotIn(("POST","/v1/chat/completions"),self.calls)
        self.state["state"] = "busy"
        self.state["current_requests"] = 2
        self.state["scheduling"]["queue"] = [{"model":"test-qwen","position":1}]
        self.guard_status = 200
        self.assertEqual((await self.ask()).text,"data: [DONE]\n\n")
        self.assertIn(("POST","/v1/chat/completions"),self.calls)

    async def test_existing_request_in_other_client_does_not_block_chat(self):
        self.state["state"] = "busy"
        self.state["current_requests"] = 1
        self.state["scheduling"]["active_users"] = [{"id":1,"requests":1}]
        self.guard_status = 200
        self.assertEqual((await self.ask()).text,"data: [DONE]\n\n")
        self.assertIn(("POST","/v1/chat/completions"),self.calls)

    async def test_signed_user_and_key_mapping(self):
        self.assertEqual((await self.ask(user=2)).status_code,403)
        self.assertEqual((await self.ask(signed=False)).status_code,403)
        self.assertFalse(self.calls)
        self.guard_status = 200
        self.assertEqual((await self.ask()).text,"data: [DONE]\n\n")
        self.assertIn(("POST","/v1/chat/completions"),self.calls)


if __name__ == "__main__":
    unittest.main()


class PyodideRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.upstream = []

        def upstream(req):
            self.upstream.append(req)
            return httpx.Response(200, stream=EventStream(), headers={
                "content-type": "application/wasm", "access-control-allow-origin": "*",
                "set-cookie": "unexpected-upstream-cookie",
            })

        gateway.http = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        self.addAsyncCleanup(gateway.http.aclose)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.web),
                                        base_url="http://gateway")
        self.addAsyncCleanup(self.client.aclose)

    async def test_runtime_assets_load_in_opaque_origin_without_forwarding_credentials(self):
        for path in ("/pyodide/pyodide.js", "/pyodide/pyodide.asm.wasm", "/pyodide/pyodide-lock.json",
                     "/pyodide/openpyxl-3.1.5-py2.py3-none-any.whl"):
            response = await self.client.get(path, headers={
                "Origin": "null", "Cookie": "strata_session=not-forwarded",
                "Authorization": "Bearer not-forwarded",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["access-control-allow-origin"], "*")
            self.assertNotIn("set-cookie", response.headers)
            self.assertEqual(str(self.upstream[-1].url), gateway.WEB + path)
            self.assertNotIn("cookie", self.upstream[-1].headers)
            self.assertNotIn("authorization", self.upstream[-1].headers)

    async def test_other_paths_and_methods_keep_normal_auth_check(self):
        for method, path in (("GET", "/api/config"), ("GET", "/pyodide/console.html"),
                             ("POST", "/pyodide/pyodide.js")):
            response = await self.client.request(method, path)
            self.assertEqual(response.status_code, 401)
        self.assertEqual(self.upstream, [])


class AudioAndStatusTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from unittest.mock import patch
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.guard = patch.dict(os.environ, {
            "CREDENTIALS_DIRECTORY": self.temp.name,
            "CHAT_CONNECTION_KEY": "connection-test",
            "CHAT_IDENTITY_SECRET": "test-internal-jwt-secret-at-least-32-bytes",
        })
        self.guard.start()
        self.addCleanup(self.guard.stop)
        self.personal = "sk-strata-demo_account1_preview"
        (Path(self.temp.name) / "router-key-1").write_text(self.personal)
        self.calls = []
        gateway.http = httpx.AsyncClient(transport=httpx.MockTransport(self.upstream))
        self.addAsyncCleanup(gateway.http.aclose)
        self.model = httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.model), base_url="http://model")
        self.web = httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.web), base_url="http://web")
        self.addAsyncCleanup(self.model.aclose)
        self.addAsyncCleanup(self.web.aclose)

    def upstream(self, req):
        self.calls.append(req)
        if req.url.path == "/api/auth/me":
            return httpx.Response(200, json={"user": {"user_id": 1}})
        if req.url.path == "/api/status":
            return httpx.Response(200, json={"active_profile": "example", "state": "idle", "slot_capacity": 4,
                "profiles": [{"id": "example", "name": "Test <name>"}], "current_requests": 0, "scheduling": {"queue": []}})
        if req.url.path == gateway.ROUTER_AUDIO_PATH:
            return httpx.Response(200, json={"text": "audio proof"}, headers={"x-asr-model": "parakeet-ultra-q8_0"})
        raise AssertionError(req.url.path)

    def auth(self, ident=1, signed=True):
        token = jwt.encode({"iss": "open-webui", "sub": "audio", "iat": int(time.time()),
            "exp": int(time.time()) + 60, "email": f"router-{ident}@active-chat.invalid"},
            os.environ["CHAT_IDENTITY_SECRET"] if signed else "incorrect-test-secret-at-least-32-bytes",
            algorithm="HS256")
        return {"authorization": "Bearer connection-test", gateway.LOCAL_HEADER: token}

    async def test_transcription_is_forwarded_with_personal_key(self):
        response = await self.model.post(gateway.ROUTER_AUDIO_PATH, headers=self.auth(),
            data={"model": "parakeet-ultra-q8_0"}, files={"file": ("sample.webm", b"test", "audio/webm")})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"text": "audio proof"})
        forwarded = self.calls[-1]
        self.assertEqual(forwarded.headers["authorization"], "Bearer " + self.personal)
        self.assertNotIn(gateway.LOCAL_HEADER, forwarded.headers)
        self.assertIn(b"parakeet-ultra-q8_0", forwarded.content)

    async def test_bad_audio_identity_and_nonmultipart_are_rejected(self):
        for headers, status in (({}, 401), (self.auth(signed=False), 403), (self.auth(ident=2), 403), (self.auth(), 400)):
            response = await self.model.post(gateway.ROUTER_AUDIO_PATH, headers=headers, json={"file": "invalid"})
            self.assertEqual(response.status_code, status)
        self.assertTrue(all(call.url.path != gateway.ROUTER_AUDIO_PATH for call in self.calls))

    async def test_status_uses_router_session_and_escapes_display_name(self):
        anonymous = await self.web.get("/preview/stato")
        self.assertEqual(anonymous.status_code, 303)
        response = await self.web.get("/preview/stato", headers={"cookie": "strata_session=abcdefghijklmnopqrst"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("Test &lt;name&gt;", response.text)
        self.assertEqual(self.calls[-1].headers["cookie"], "strata_session=abcdefghijklmnopqrst")
