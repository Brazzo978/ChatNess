import asyncio
import unittest

import test_studio as fixtures


class DocumentTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.StudioTest.asyncSetUp
    upstream = fixtures.StudioTest.upstream
    api = fixtures.StudioTest.api
    new = fixtures.StudioTest.new
    ask = fixtures.StudioTest.ask

    async def test_versions_scope_and_conflict(self):
        chat = await self.new()
        doc = chat + "/document"
        self.assertEqual((await self.api(doc)).json(), {"text": "", "versions": [], "version": 0})
        responses = await asyncio.gather(*(self.api(doc, "PUT", json={"version": 0, "text": "# Alba " + str(i)})
                                           for i in range(2)))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        self.assertTrue((await self.api(chat)).json()["title"].startswith("Alba"))
        for i in range(1, 15):
            r = await self.api(doc, "PUT", json={"version": i, "text": "Bòzza " + str(i)})
            self.assertEqual(r.status_code, 200)
        data = (await self.api(doc, "PUT", json={"version": 15, "text": "Bòzza 14"})).json()
        self.assertEqual([x["version"] for x in data["versions"]], list(range(15, 3, -1)))
        self.assertEqual((await self.api(doc, uid=2)).status_code, 404)
        self.assertEqual((await self.api(doc, "PUT", 2, json={"version": 15, "text": "A"})).status_code, 404)
        self.assertEqual((await self.api(doc, "PUT", json={"version": 15, "text": "x"*100001})).status_code, 400)
        for word, hits in [("BÒZZA 14", 1), ("Bòzza 13", 0)]:
            found = (await self.api("library", "POST", json={"query": word})).json()
            self.assertEqual(len(found["matches"]), hits)

    async def test_branch_and_search(self):
        chat = await self.new()
        await self.ask(chat, "A")
        await self.ask(chat, "dettaglio €")
        self.assertEqual((await self.api(chat + "/fork", "POST", 2, json={"turn": 0})).status_code, 404)
        self.assertEqual((await self.api(chat + "/fork", "POST", json={"turn": 2})).status_code, 409)
        fork = (await self.api(chat + "/fork", "POST", json={"turn": 0})).json()["id"]
        self.assertEqual(len((await self.api("chats/" + fork)).json()["messages"]), 2)
        for word, expected in [("dettaglio", 1), ("risposta", 2), ("in corso", 0), ("%", 0)]:
            self.assertEqual(len((await self.api("library", "POST", json={"query": word})).json()["matches"]), expected)
        await self.api(chat, "DELETE")
        self.assertEqual((await self.ask("chats/" + fork, "continua")).status_code, 200)

    async def test_pin_and_cascade(self):
        chat = await self.new()
        await self.api(chat + "/document", "PUT", json={"version": 0, "text": "Un documento"})
        for value in (True, False, True):
            self.assertEqual((await self.api(chat + "/pin", "POST", json={"pinned": value})).status_code, 200)
            self.assertEqual(bool((await self.api("library")).json()["pinned"]), value)
        none = {"matches": [], "pinned": [], "documents": []}
        self.assertEqual((await self.api("library", "POST", 2, json={"query":"documento"})).json(), none)
        self.assertEqual((await self.api(chat + "/pin", "POST", 2, json={"pinned": False})).status_code, 404)
        await self.api(chat, "DELETE")
        self.assertEqual((await self.api("library")).json(), none)

    async def test_sandbox_headers(self):
        hdr = {"cookie": "strata_session=" + self.cookies[1]}
        frame = await self.ui.get("/chat/lab-frame.html", headers=hdr)
        self.assertEqual(frame.status_code, 200)
        self.assertNotIn("__STRATA_LAB_", frame.text)
        self.assertIn("sandbox allow-scripts", frame.headers["content-security-policy"])
        self.assertIn("connect-src 'none'", frame.headers["content-security-policy"])
        self.assertNotEqual(frame.text, (await self.ui.get("/chat/lab-frame.html", headers=hdr)).text)
        self.assertEqual((await self.ui.get("/chat/",headers=hdr)).headers["x-frame-options"], "DENY")
        self.assertEqual((await self.ui.get("/chat/lab-frame.html")).status_code, 303)
