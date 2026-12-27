"""Local-only development demo. Run: python demo.py"""
import asyncio
from contextlib import asynccontextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI, Request
from starlette.responses import JSONResponse, RedirectResponse, Response
import studio_api
import studio_autorich
import studio_tools
import studio_rich
import studio_visual

HOST = "127.0.0.1"
PORT = 8765
MODEL_NAME = "Demo locale · risposte simulate"
ANSWER = ("Questa è una risposta simulata: nessun modello o servizio esterno è stato utilizzato.\n\n"
          "| Elemento | Stato |\n| --- | --- |\n| Streaming | Simulato |\n"
          "| Cronologia | Temporanea |\n| Dati | Esempio |\n\n"
          "Puoi interrompere la risposta con Stop e ritrovarla nella cronologia della sessione.")
ALLOWED_API = re.compile(r"/chat-api/(?:me|library|chats(?:/[a-f0-9]{32}(?:/(?:send|stop|document|fork|pin))?)?)\Z")


class DemoStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        for start in range(0, len(ANSWER), 9):
            await asyncio.sleep(.14)
            data = {"choices": [{"delta": {"content": ANSWER[start:start + 9]}}]}
            yield ("data: " + json.dumps(data, ensure_ascii=False) + "\n\n").encode()
        yield b"data: [DONE]\n\n"


def create_app(port=PORT):
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    authority = f"{HOST}:{port}"
    origin = f"http://{authority}"
    session = secrets.token_urlsafe(32)
    gateway = SimpleNamespace(ROUTER="http://demo.invalid", MODEL="http://demo.invalid",
        PUBLIC=origin, LOGIN=origin, PUBLIC_LOGIN=None, LOCAL_HEADER="x-demo-identity",
        ALIAS="demo", MAX_JSON=16 * 1024 * 1024, identity=lambda actor: "demo@invalid")

    async def router_user(*, cookie=None, key=None):
        if cookie and secrets.compare_digest(cookie, session):
            return {"user_id": 1, "username": "demo", "display_name": "Demo locale", "role": "user"}
        return None

    gateway.router_user = router_user

    async def upstream(request):
        if request.url.host != "demo.invalid":
            return httpx.Response(403)
        if request.url.path == "/api/status" and request.method == "GET":
            return httpx.Response(200, json={"active_profile": "demo", "state": "idle",
                "profiles": [{"id": "demo", "name": MODEL_NAME, "max_parallel": 1}],
                "backend": {"ready": True, "active_profile": "demo", "parallel": 1}})
        if request.url.path == "/v1/chat/completions" and request.method == "POST":
            return httpx.Response(200, stream=DemoStream())
        return httpx.Response(404)

    async def generate(job):
        # Only the deterministic local transport is reachable; input is never executed.
        if job.text.strip().casefold() in {"demo", "rich", "rich chat"}:
            data = [{"giorno":d,"visite":v} for d,v in zip(("Lun","Mar","Mer","Gio","Ven"), (20, 35, 28, 65, 85))]
            blocks = [
                {"type":"chart","id":"chart","chartType":"line","xKey":"giorno",
                 "series":[{"dataKey":"visite","label":"Accessi"}],"data":data},
                {"type":"form","id":"form","title":"Configura le risorse",
                 "fields":[{"type":"slider","id":"cpu","label":"CPU","min":2,"max":16,"step":1,"value":4,"unit":"vCPU"},
                           {"type":"slider","id":"ram","label":"Memoria","min":4,"max":64,"step":4,"value":8,"unit":"GB"}]},
                {"type":"checklist","id":"todo","title":"Prova gli strumenti",
                 "items":[{"id":"a","label":"Passa alle barre"},{"id":"b","label":"Sposta un cursore"},
                          {"id":"c","label":"Esporta i dati"}]}]
            blocks.append({"type":"diagram","id":"flow","title":"Come lavora l’assistente",
                           "nodes":[{"id":"a","label":"Assistente"},{"id":"s","label":"Ricerca"},
                                    {"id":"r","label":"Lettore web"}],
                           "edges":[{"from":"a","to":"s"},{"from":"a","to":"r"}]})
            ui = studio_rich.parse_payload(json.dumps({"version":studio_rich.VERSION,
                "blocks":[{"type":"grid","id":"start","columns":2,"children":blocks}]}))
            await job.emit({"kind":"rich","action":"render","label":"Esempio interattivo","ui":ui,"fallback":True})
            await job.emit({"type":"delta","text":studio_visual._outline({"blocks":blocks})})
            return
        if await studio_rich.direct(job):
            return
        # Simulate the planner's decision only for locally verifiable tools.
        # Both the calculations and the rendered result use production code.
        if job.rich and job.reply.get("style") == "auto":
            if studio_rich._PLAIN.search(job.text):
                job.reply["plain"] = True
            tool = studio_autorich.offer(job.text)
            if tool == "analyze" or tool == "configure" and studio_autorich._ranges(job.text):
                job.reply.update(presentation_action=tool,
                                 presentation_hint="chart" if tool == "analyze" else "form")
                if await studio_autorich.direct_given(job):
                    return
                job.reply.pop("presentation_action")
                job.reply.pop("presentation_hint")
        await studio_api.complete(gateway, job.actor, job.profile, None, [], job.emit)

    real_dispatch = studio_api.dispatch
    async def dispatch(g, request, path, actor, cookie):
        result = await real_dispatch(g, request, path, actor, cookie)
        if path == "me":
            result["tools"].update(personal_context=False, automations=False, video=False)
        return result

    original_accept = studio_api.Job.accept

    async def accept(job):
        if (job.form.get("web", "0") != "0" or job.form.get("research", "0") != "0"
                or job.form.getlist("files")):
            raise studio_api.Failure("Web, ricerca e allegati sono disabilitati nella demo.", 403)
        await original_accept(job)

    def capabilities(_profile):
        return {"web": False, "audio": False, "vision": False, "workspace": False,
                "extensions": [], "max_files": 0, "max_bytes": 0}

    @asynccontextmanager
    async def lifespan(app):
        with tempfile.TemporaryDirectory(prefix="chatness-demo-") as temporary:
            env = {"STUDIO_DB": str(Path(temporary) / "chat.sqlite"), "STUDIO_PREVIEW": "1",
                   "CHAT_CONNECTION_KEY": secrets.token_urlsafe(32),
                   "CHAT_IDENTITY_SECRET": secrets.token_urlsafe(32), "CHAT_EFFORT_PROFILES": ""}
            with patch.dict(os.environ, env), patch.object(studio_api.Job, "generate", generate), \
                 patch.object(studio_api.Job, "accept", accept), patch.object(studio_api, "dispatch", dispatch), \
                 patch.object(studio_tools, "capabilities", capabilities):
                # The workspace flag is checked separately in newer snapshots.
                vm = getattr(studio_api, "studio_vm", None)
                with patch.object(vm, "enabled", return_value=False) if vm else nullcontext():
                    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream), trust_env=False) as client:
                        gateway.http = client
                        try:
                            yield
                        finally:
                            await studio_api.shutdown()
                            studio_api.storage.cache_clear()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request, call_next):
        if request.headers.get("host") != authority:
            return Response(status_code=403)
        sent_origin = request.headers.get("origin")
        if (sent_origin is not None and sent_origin != origin) or (request.method not in ("GET", "HEAD") and sent_origin != origin):
            return Response(status_code=403)
        path = request.url.path
        if path.startswith("/chat-api/") and not ALLOWED_API.fullmatch(path):
            return JSONResponse({"error": "Funzione non disponibile nella demo locale."}, status_code=403)
        if path in ("/chat/lab-frame.html", "/chat/lab-frame.js") or path.startswith("/pyodide/"):
            return Response(status_code=404)
        return await call_next(request)

    @app.get("/")
    async def login():
        response = RedirectResponse("/chat/", status_code=303)
        response.set_cookie("strata_session", session, httponly=True, samesite="strict", path="/")
        return response

    studio_api.install(app, gateway)
    return app


if __name__ == "__main__":
    import uvicorn
    print(f"ChatNess demo locale: http://{HOST}:{PORT}/ (risposte simulate)", flush=True)
    uvicorn.run(create_app(), host=HOST, port=PORT, proxy_headers=False)
