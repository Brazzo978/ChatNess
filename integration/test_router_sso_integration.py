"""Integration with an isolated copy of the router and two ordinary accounts."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

import httpx
from cryptography.fernet import Fernet

import gateway
from managed_keys import ManagedKeys

sys.path.insert(0,str(Path(__file__).parent/"router-stage"))
from router import Config, Profile, create_app


class Controller:
    async def activate(self, profile):
        raise AssertionError("Chat Web attempted to switch the model")


async def test(home):
    os.environ["STRATA_ROUTER_API_KEY"] = "unused-legacy-test"
    os.environ["CHAT_PROVISION_SECRET"] = "session-to-provision-test"
    os.environ["CREDENTIALS_DIRECTORY"] = str(home)
    gateway.managed = ManagedKeys(home/"keys.sqlite3",Fernet.generate_key())
    cfg = Config(profiles=[Profile(id="qwen",aliases=["qwen"],base_url="http://backend",
                                   upstream_model="qwen",max_parallel=4)],
                 initial_profile="qwen",switch_policy="lease_fifo",management_db=str(home/"router.sqlite3"))
    async def respond(req):
        return httpx.Response(200,json={"model":"qwen","choices":[],
            "usage":{"prompt_tokens":12,"completion_tokens":2,"total_tokens":14}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as backend:
        router = create_app(cfg,client=backend,controller=Controller())
        store = router.state.store
        a=store.create_user("test_a","Test A","strong-private-test-password-a",max_slots=2)
        b=store.create_user("test_b","Test B","strong-private-test-password-b",max_slots=1)
        async with router.router.lifespan_context(router):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=router)) as client:
                gateway.http = client
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway.model),base_url="http://connector") as connector:
                    async def provision(user):
                        session=store.create_session(user.user_id)
                        res=await connector.post("/internal/provision",headers={
                            "Authorization":"Bearer session-to-provision-test","Cookie":"strata_session="+session})
                        assert res.status_code==204, res.status_code
                    await asyncio.gather(provision(a),provision(a),provision(b))
                    for account, limit in ((a,2),(b,1)):
                        key=gateway.account_key(account.user_id)
                        rows=store.list_keys(account.user_id,principal=account)
                        assert len(rows)==1 and rows[0]["name"].startswith("Chat Web · Default")
                        raw={"Authorization":"Bearer "+key}
                        info=await client.get(gateway.ROUTER+"/api/auth/me",headers=raw)
                        actor=info.json()["user"]
                        assert actor["user_id"]==account.user_id and actor["max_slots"]==limit
                        sent=await client.post(gateway.ROUTER+"/v1/chat/completions",
                            headers={**raw,"X-Strata-Active-Only":"1"},json={"model":"qwen","messages":[]})
                        assert sent.status_code==200
                        assert store.usage(account.user_id)["by_user_model"][0]["prompt_tokens"]==12
                    assert gateway.account_key(a.user_id)!=gateway.account_key(b.user_id)
                    denied=store.list_keys(b.user_id,principal=b)[0]["id"]
                    store.revoke_key(denied,b)
                    await provision(b)
                    blocked=await client.get(gateway.ROUTER+"/api/auth/me",headers={
                        "Authorization":"Bearer "+gateway.account_key(b.user_id)})
                    assert blocked.status_code==401 and len(store.list_keys(b.user_id,principal=b))==1
                    print("Router integration PASS: automatic personal keys, 2/1 slots inherited, usage separated, revocation respected")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(test(Path(d)))
