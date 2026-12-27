"""Private, recoverable issuance of the router's per-account Chat Web key."""
import asyncio
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from cryptography.fernet import Fernet
import httpx

TOKEN = re.compile(r"sk-strata-[A-Za-z0-9_-]+")


class ProvisionError(Exception):
    pass


class ManagedKeys:
    def __init__(self, path: Path, encryption_key: bytes):
        self.path = path
        self.cipher = Fernet(encryption_key)
        self.lock = asyncio.Lock()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS managed_keys (
                account_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                key_id INTEGER,
                encrypted_key BLOB
            )""")
        path.chmod(0o600)

    def entry(self, account_id):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT name, key_id, encrypted_key FROM managed_keys
                                 WHERE account_id=?""", (account_id,)).fetchone()

    def get(self, account_id):
        entry = self.entry(account_id)
        if entry and entry[2]:
            return self.cipher.decrypt(entry[2]).decode("ascii")
        return None

    async def ensure(self, http: httpx.AsyncClient, router: str, account_id: int, cookie: str):
        """Issue only against the verified user's session, never a shared API key."""
        headers = {"Cookie":"strata_session="+cookie, "Origin":router}
        async with self.lock:
            entry = self.entry(account_id)
            if entry and entry[2]:
                # A recorded key is deliberately not regenerated after revocation.
                return
            try:
                if entry:
                    # Recover if issuance previously succeeded but the process died before
                    # persisting the returned secret. Only revoke our exact pending key.
                    keys = await http.get(router+"/api/keys", headers=headers, timeout=6)
                    keys.raise_for_status()
                    for item in keys.json()["keys"]:
                        if item.get("name") == entry[0] and item.get("revoked_at") is None:
                            if item.get("user_id") != account_id or type(item.get("id")) is not int:
                                raise ProvisionError("Unexpected key owner")
                            undone = await http.delete(f'{router}/api/keys/{item["id"]}', headers=headers, timeout=6)
                            undone.raise_for_status()
                name = "Chat Web · Default [" + secrets.token_hex(8) + "]"
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute("""INSERT INTO managed_keys(account_id, name) VALUES (?, ?)
                                  ON CONFLICT(account_id) DO UPDATE SET name=excluded.name""",
                               (account_id,name))
                issued = await http.post(router+"/api/keys", headers=headers, json={"name":name}, timeout=6)
                issued.raise_for_status()
                body = issued.json()
                item, key = body["item"], body["key"]
                if item.get("user_id") != account_id or type(item.get("id")) is not int or item.get("name") != name:
                    raise ProvisionError("Unexpected key owner")
                if not isinstance(key,str) or not TOKEN.fullmatch(key):
                    raise ProvisionError("Unexpected key format")
                encrypted = self.cipher.encrypt(key.encode("ascii"))
                with closing(sqlite3.connect(self.path)) as db, db:
                    updated = db.execute("""UPDATE managed_keys SET key_id=?, encrypted_key=?
                                            WHERE account_id=? AND name=? AND encrypted_key IS NULL""",
                                         (item["id"],encrypted,account_id,name))
                    if updated.rowcount != 1:
                        raise ProvisionError("Managed key record changed during issuance")
            except (httpx.HTTPError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
                raise ProvisionError("Router key provisioning failed") from exc
