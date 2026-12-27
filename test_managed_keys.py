import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest

from cryptography.fernet import Fernet
import httpx

import gateway
from managed_keys import ManagedKeys


class ManagedKeyTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        os.environ["CREDENTIALS_DIRECTORY"] = temp.name
        os.environ["CHAT_PROVISION_SECRET"] = "local-provision-test"
        self.encryption = Fernet.generate_key()
        gateway.managed = ManagedKeys(self.directory/"keys.sqlite3",self.encryption)
        self.cookies = {"a"*30:2, "b"*30:3}
        self.created = []
        self.rows = []
        self.revoked = []
        self.upstream = httpx.AsyncClient(transport=httpx.MockTransport(self.router))
        gateway.http = self.upstream
        self.addAsyncCleanup(self.upstream.aclose)
        self.app = httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.model),base_url="http://bridge")
        self.addAsyncCleanup(self.app.aclose)

    def router(self, request):
        path = request.url.path
        cookie = request.headers.get("cookie","").removeprefix("strata_session=")
        owner = self.cookies.get(cookie)
        if path == "/api/auth/me":
            if owner:
                return httpx.Response(200,json={"user":{"user_id":owner}})
            return httpx.Response(401)
        assert owner
        assert request.headers.get("origin") == gateway.ROUTER
        if request.method == "POST" and path == "/api/keys":
            body = json.loads(request.content)
            assert set(body) == {"name"}
            i = len(self.rows)+1
            key = "sk-strata-test_" + str(owner) + "_" + str(i)
            row = {"id":i,"user_id":owner,"name":body["name"],"revoked_at":None}
            self.created.append(key)
            self.rows.append(row)
            return httpx.Response(200,json={"key":key,"item":row})
        if request.method == "GET" and path == "/api/keys":
            return httpx.Response(200,json={"keys":[r for r in self.rows if r["user_id"]==owner]})
        if request.method == "DELETE" and path.startswith("/api/keys/"):
            row = next(r for r in self.rows if r["id"]==int(path.rsplit("/",1)[1]))
            assert row["user_id"] == owner
            row["revoked_at"] = 1
            self.revoked.append(row["id"])
            return httpx.Response(200,json={"ok":True})
        raise AssertionError(f"Unexpected operation {request.method} {path}")

    async def provision(self,cookie,secret="local-provision-test"):
        return await self.app.post("/internal/provision",headers={
            "Authorization":"Bearer "+secret, "Cookie":"strata_session="+cookie})

    async def test_first_login_creates_one_distinct_key_per_user(self):
        replies = await asyncio.gather(self.provision("a"*30),self.provision("a"*30),self.provision("b"*30))
        self.assertEqual([r.status_code for r in replies], [204,204,204])
        self.assertTrue(all(not r.content for r in replies))
        self.assertEqual([r["user_id"] for r in self.rows], [2,3])
        self.assertNotEqual(gateway.account_key(2),gateway.account_key(3))
        self.assertIsNone(gateway.account_key(4))
        db=self.directory/"keys.sqlite3"
        self.assertFalse(any(k.encode() in db.read_bytes() for k in self.created))
        key=gateway.account_key(2)
        gateway.managed=ManagedKeys(db,self.encryption)
        self.assertEqual(gateway.account_key(2),key)
        self.assertEqual((await self.provision("a"*30)).status_code,204)
        self.assertEqual(len(self.rows),2)

    async def test_invalid_identity_does_not_create_keys(self):
        self.assertEqual((await self.provision("a"*30,secret="wrong")).status_code,401)
        self.assertEqual((await self.provision("c"*30)).status_code,401)
        self.assertFalse(self.rows)

    async def test_existing_mapping_and_revocation_are_preserved(self):
        (self.directory/"router-key-2").write_text("sk-strata-explicit_default")
        self.assertEqual((await self.provision("a"*30)).status_code,204)
        self.assertEqual(gateway.account_key(2),"sk-strata-explicit_default")
        self.assertFalse(self.rows)
        await self.provision("b"*30)
        previous=self.rows[0]
        previous["revoked_at"]=1
        await self.provision("b"*30)
        self.assertEqual(len(self.rows),1)
        self.assertEqual(previous["revoked_at"],1)

    async def test_recover_stale_pending_issuance_without_touching_other_keys(self):
        import sqlite3
        from contextlib import closing
        name="Chat Web · Default [pending]"
        with closing(sqlite3.connect(gateway.managed.path)) as db, db:
            db.execute("INSERT INTO managed_keys(account_id,name) VALUES (?,?)",(2,name))
        self.rows.extend([
            {"id":1,"user_id":2,"name":name,"revoked_at":None},
            {"id":2,"user_id":2,"name":"Personal default","revoked_at":None},
        ])
        self.assertEqual((await self.provision("a"*30)).status_code,204)
        self.assertEqual(self.revoked,[1])
        self.assertIsNone(self.rows[1]["revoked_at"])
        self.assertEqual(gateway.account_key(2),"sk-strata-test_2_3")


if __name__ == "__main__":
    unittest.main()
