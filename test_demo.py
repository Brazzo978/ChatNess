import asyncio
import json
import unittest

import httpx
import demo


class DemoTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = demo.create_app()
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                        base_url="http://127.0.0.1:8765", follow_redirects=True)

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)

    async def login(self):
        response = await self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("strata_session", self.client.cookies)
        return response

    def headers(self):
        return {"Origin": "http://127.0.0.1:8765", "X-Strata-Chat": "1"}

    async def test_login_page_model_and_blocked_tools(self):
        await self.login()
        me = (await self.client.get("/chat-api/me")).json()
        self.assertEqual(me["model"]["name"], demo.MODEL_NAME)
        self.assertEqual((await self.client.get("/chat-api/library")).status_code, 200)
        self.assertFalse(me["tools"]["web"])
        self.assertFalse(me["tools"].get("workspace"))
        self.assertEqual((await self.client.get("/chat/lab-frame.html")).status_code, 404)
        self.assertEqual((await self.client.post("/chat-api/assist", headers=self.headers())).status_code, 403)

    async def test_host_origin_and_session_isolation(self):
        self.assertEqual((await self.client.get("/", headers={"Host": "evil.example:8765"})).status_code, 403)
        self.assertEqual((await self.client.get("/", headers={"Origin": "http://evil.example"})).status_code, 403)
        await self.login()
        self.assertEqual((await self.client.post("/chat-api/chats", headers={"Origin": "http://evil.example", "X-Strata-Chat": "1"})).status_code, 403)
        self.assertEqual((await self.client.post("/chat-api/chats", headers={"X-Strata-Chat": "1"})).status_code, 403)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:8765") as stranger:
            self.assertEqual((await stranger.get("/chat-api/me")).status_code, 401)

    async def test_stream_history_and_reject_web(self):
        await self.login()
        chat = (await self.client.post("/chat-api/chats", headers=self.headers())).json()["id"]
        url = f"/chat-api/chats/{chat}/send"
        rejected = await self.client.post(url, headers=self.headers(), files={"text": (None, "hello"), "web": (None, "1")})
        self.assertEqual(rejected.status_code, 403)
        result = await self.client.post(url, headers=self.headers(), files={"text": (None, "hello"), "web": (None, "0")})
        self.assertEqual(result.status_code, 200)
        events = [json.loads(line) for line in result.text.splitlines()]
        self.assertGreater(sum(event["type"] == "delta" for event in events), 2)
        self.assertEqual(events[-1]["status"], "done")
        history = (await self.client.get(f"/chat-api/chats/{chat}")).json()
        self.assertIn("| Elemento | Stato |", history["messages"][-1]["content"])

    async def test_rich_sample_and_disabled_privileged_features(self):
        await self.login()
        tools = (await self.client.get("/chat-api/me")).json()["tools"]
        self.assertFalse(any(tools[k] for k in ("personal_context","automations","video","workspace")))
        chat = (await self.client.post("/chat-api/chats", headers=self.headers())).json()["id"]
        result = await self.client.post(f"/chat-api/chats/{chat}/send", headers=self.headers(),
            files={"text":(None,"demo"),"web":(None,"0"),"style":(None,"auto")})
        self.assertEqual(result.status_code, 200)
        saved = (await self.client.get(f"/chat-api/chats/{chat}")).json()["messages"][-1]
        event = next(e for e in saved["events"] if e["kind"]=="rich")
        layout, = event["ui"]["blocks"]
        self.assertEqual((layout["type"],layout["columns"]), ("grid",2))
        self.assertEqual([x["type"] for x in layout["children"]],["chart","form","checklist","diagram"])
        self.assertIn("Assistente → Ricerca",saved["content"])

    async def test_automatic_views_are_derived_from_the_input(self):
        await self.login()
        for text, expected in (
                ("Vendite: gennaio 100, febbraio 135, marzo 80, aprile 170. Come vanno?", "chart"),
                ("Posso provare da 2 a 8 core e da 4 a 16 GB di RAM. Aiutami a decidere.", "form"),
                ("Solo testo. Vendite: gennaio 100, febbraio 135, marzo 80, aprile 170.", None)):
            chat = (await self.client.post("/chat-api/chats", headers=self.headers())).json()["id"]
            r = await self.client.post(f"/chat-api/chats/{chat}/send", headers=self.headers(),
                files={"text":(None,text),"web":(None,"0"),"style":(None,"auto")})
            frames = [json.loads(d) for d in r.text.splitlines()]
            self.assertEqual(frames[0]["type"],"accepted")
            self.assertEqual(frames[-1]["status"],"done")
            saved = (await self.client.get(f"/chat-api/chats/{chat}")).json()["messages"][-1]
            views = [e for e in saved["events"] if e["kind"] == "rich"]
            if not expected:
                self.assertEqual(views,[])
                self.assertTrue(saved["plain"])
                continue
            event, = views
            self.assertTrue(event["automatic"])
            block, = event["ui"]["blocks"]
            self.assertEqual(block["type"],expected)
            if expected=="chart":
                self.assertIn("70%",saved["content"])
                self.assertEqual([x["c1"] for x in block["data"]],[100,135,80,170])
            else:
                self.assertEqual([x["max"] for x in block["fields"]],[8,16])
                self.assertIn("RAM",saved["content"])

    async def test_stop(self):
        await self.login()
        chat = (await self.client.post("/chat-api/chats", headers=self.headers())).json()["id"]
        pending = asyncio.create_task(self.client.post(f"/chat-api/chats/{chat}/send", headers=self.headers(),
            files={"text": (None, "hello"), "web": (None, "0")}))
        for _ in range(100):
            await asyncio.sleep(.02)
            item = (await self.client.get(f"/chat-api/chats/{chat}")).json()
            if item.get("messages") and item["messages"][-1].get("content"):
                break
        else:
            self.fail("No streaming output before timeout")
        self.assertEqual((await self.client.post(f"/chat-api/chats/{chat}/stop", headers=self.headers())).status_code, 200)
        events = [json.loads(line) for line in (await pending).text.splitlines()]
        self.assertEqual(events[-1]["status"], "stopped")
        item = (await self.client.get(f"/chat-api/chats/{chat}")).json()
        self.assertEqual(item["messages"][-1]["status"], "stopped")
