"""Documents are versioned independently from conversation turns."""
import asyncio
import os
import re
import secrets
import time

from studio_api import Failure, checked_text, now, read_object, storage


def library(store, owner, query):
    with store.connect() as db:
        flags = {"pinned": [row[0] for row in db.execute("SELECT chat FROM pins WHERE owner=?", (owner,))],
                 "documents": [row[0] for row in db.execute(
                     "SELECT DISTINCT chat FROM documents WHERE owner=?", (owner,))], "matches": []}
        if query:
            db.create_function("contains_text", 1, lambda text: query in (text or "").casefold())
            flags["matches"] = [row[0] for row in db.execute("""
                SELECT id FROM chats c WHERE owner=? AND (
                    contains_text(title) OR EXISTS (
                        SELECT 1 FROM turns t WHERE t.owner=c.owner AND t.chat=c.id
                          AND (contains_text(t.prompt) OR contains_text(json_extract(t.reply,'$.content'))))
                    OR contains_text((SELECT text FROM documents d WHERE d.owner=c.owner AND d.chat=c.id
                                      ORDER BY version DESC LIMIT 1)))""", (owner,))]
        return flags


def operate(store, key, action, changes):
    with store.connect(write=changes is not None) as db:
        item = store.find(db, key)
        if action == "pin":
            if type(changes.get("pinned")) is not bool:
                raise Failure("Stato non valido.")
            db.execute("INSERT OR IGNORE INTO pins VALUES (?,?)" if changes["pinned"]
                       else "DELETE FROM pins WHERE owner=? AND chat=?", key)
            return {"ok": True}
        if action == "fork":
            turn = changes.get("turn")
            if type(turn) is not int or not 0 <= turn < 2**31:
                raise Failure("Numero di risposta non valido.")
            if not db.execute("SELECT 1 FROM turns WHERE owner=? AND chat=? AND pos=? AND live=0",
                              (*key, turn)).fetchone():
                raise Failure("La risposta non è disponibile. Aggiorna la chat.", 409)
            new_key = key[0], secrets.token_hex(16)
            db.execute("INSERT INTO chats VALUES (?,?,?,?)", (*new_key, ("Da " + item["title"])[:120], now()))
            db.execute("""INSERT INTO turns(owner,chat,pos,prompt,files,parts,reply,token,live,beat)
                          SELECT owner,?,pos,prompt,files,parts,reply,lower(hex(randomblob(16))),0,?
                          FROM turns WHERE owner=? AND chat=? AND pos<=? AND live=0""",
                       (new_key[1], time.time(), *key, turn))
            return store.find(db, new_key)
        if changes is not None:
            text = checked_text(changes.get("text"), 100000, "Testo", required=False)
            last = db.execute("SELECT version,text FROM documents WHERE owner=? AND chat=? "
                              "ORDER BY version DESC LIMIT 1", key).fetchone()
            version = last["version"] if last else 0
            if type(changes.get("version")) is not int or changes["version"] != version:
                raise Failure("Il documento è cambiato in un’altra scheda. Rivedi le modifiche prima di salvare.", 409)
            if text != (last["text"] if last else ""):
                stamp = now()
                db.execute("INSERT INTO documents VALUES (?,?,?,?,?)", (*key, version + 1, text, stamp))
                db.execute("DELETE FROM documents WHERE owner=? AND chat=? AND version<=?", (*key, version - 11))
                title = item["title"]
                if not version and title == "Nuova chat" and text.strip():
                    title = text.strip().splitlines()[0].lstrip("# ").strip()[:70] or "Documento"
                db.execute("UPDATE chats SET title=?,updated=? WHERE owner=? AND id=?", (title, stamp, *key))
        versions = [dict(row) for row in db.execute(
            "SELECT version,text,updated_at FROM documents WHERE owner=? AND chat=? ORDER BY version DESC", key)]
        return {**(versions[0] if versions else {"text": "", "version": 0}), "versions": versions}


async def dispatch(g, request, path, actor, cookie):
    store = await asyncio.to_thread(storage, os.getenv("STUDIO_DB"))
    owner = actor["user_id"]
    if path == "library":
        if request.method not in ("GET", "POST"):
            raise Failure("Metodo non valido.", 405)
        data = await read_object(request, 4096) if request.method == "POST" else {}
        query = checked_text(data.get("query", ""), 120, "Testo", required=False).strip().casefold()
        return await asyncio.to_thread(library, store, owner, query)
    match = re.fullmatch(r"chats/([a-f0-9]{32})/(document|fork|pin)", path)
    if not match:
        raise Failure("Percorso non trovato.", 404)
    chat, action = match.groups()
    if request.method not in (("GET", "PUT") if action == "document" else ("POST",)):
        raise Failure("Metodo non valido.", 405)
    data = None if request.method == "GET" else await read_object(request, 1200100 if action == "document" else 4096)
    return await asyncio.to_thread(operate, store, (owner, chat), action, data)
