"""Strata Chat and Open WebUI ingress with per-account resident-only model connection."""
from contextlib import asynccontextmanager
from html import escape
import hmac
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
import asyncio
import anyio
import httpx
import jwt
import websockets

import studio_api
from managed_keys import ManagedKeys, ProvisionError, TOKEN
from public_login import BIND, SESSION, PublicLogin

ROUTER = os.getenv("CHAT_ROUTER_URL", "http://127.0.0.1:8090")
WEB = os.getenv("CHAT_WEB_URL", "http://127.0.0.1:8098")
PUBLIC = os.getenv("CHAT_PUBLIC_URL", "http://127.0.0.1:8097")
LOGIN = os.getenv("CHAT_LOGIN_URL", "http://127.0.0.1:8090/")
ALIAS = "router-attivo"
IDENTITY_DOMAIN = "active-chat.invalid"
MAX_JSON = 16 * 1024 * 1024
ROUTER_AUDIO_PATH = "/v1/audio/transcriptions"
WEBUI_AUDIO_PATH = "api/v1/audio/transcriptions"
HOP = {
    "connection", "transfer-encoding", "keep-alive", "proxy-authenticate",
    "proxy-authorization", "te", "trailer", "upgrade", "content-length",
}
INBOUND_IDENTITY = {"x-active-chat-email", "x-active-chat-name", "x-active-chat-role"}
LOCAL_HEADER = "x-openwebui-user-jwt"
PYODIDE_RUNTIME = re.compile(
    rb"/pyodide/(?:pyodide(?:\.asm)?\.(?:js|mjs|wasm)|pyodide-lock\.json|"
    rb"python_stdlib\.zip|[A-Za-z0-9][A-Za-z0-9._+-]{0,179}\.whl)"
)
PYODIDE_HEADERS = {
    "content-type", "content-length", "content-encoding", "last-modified", "etag",
    "cache-control", "vary", "access-control-allow-origin",
}
MODEL = os.getenv("CHAT_MODEL_URL", "http://127.0.0.1:8099")
PUBLIC_LOGIN = PublicLogin(os.environ["CHAT_ROUTER_ORIGIN"],os.environ["CHAT_WEB_ORIGIN"],
                           os.environ["CHAT_EDGE_PEER"],os.environ["CHAT_EDGE_SECRET"]) if os.environ.get("CHAT_WEB_ORIGIN") else None
ROUTER_COOKIE = re.compile(r"[A-Za-z0-9_-]{20,128}")
http: httpx.AsyncClient
managed: ManagedKeys | None = None


@asynccontextmanager
async def net(app):
    global http
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5), trust_env=False) as http:
        cleaner = asyncio.create_task(studio_api.housekeeping()) if app is web else None
        try:
            yield
        finally:
            if cleaner:
                cleaner.cancel()
                await asyncio.gather(cleaner, return_exceptions=True)
                await studio_api.shutdown()


@asynccontextmanager
async def model_net(app):
    global managed
    state = os.environ.get("STATE_DIRECTORY")
    creds = os.environ.get("CREDENTIALS_DIRECTORY")
    if state and creds:
        encryption_key = (Path(creds)/"managed-key-encryption").read_bytes().strip()
        managed = ManagedKeys(Path(state)/"router-keys.sqlite3",encryption_key)
    async with net(app):
        yield


web = FastAPI(lifespan=net, docs_url=None, redoc_url=None, openapi_url=None)
model = FastAPI(lifespan=model_net, docs_url=None, redoc_url=None, openapi_url=None)


def error(status, code, message):
    return JSONResponse({"error":{"type":code,"code":code,"message":message}}, status_code=status)


async def router_user(*, cookie=None, key=None):
    if cookie:
        if not ROUTER_COOKIE.fullmatch(cookie):
            return None
        headers = {"Cookie":"strata_session="+cookie}
    elif key:
        headers = {"Authorization":"Bearer "+key}
    else:
        return None
    try:
        response = await http.get(ROUTER+"/api/auth/me", headers=headers, timeout=6)
        response.raise_for_status()
        actor = response.json()["user"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
    return actor if type(actor.get("user_id")) is int and actor["user_id"] > 0 else None


def identity(actor):
    return f'router-{actor["user_id"]}@{IDENTITY_DOMAIN}'


def forward_headers(incoming, actor):
    filtered = {k:v for k,v in incoming.items()
                if k not in HOP | INBOUND_IDENTITY | {"host","cookie","x-forwarded-host","x-forwarded-for",
                                                      "x-forwarded-proto","forwarded","x-active-chat-edge"}}
    cookies = [c.strip() for c in incoming.get("cookie","").split(";")
               if c.strip() and c.split("=",1)[0].strip() not in ("strata_session",BIND,SESSION)]
    if cookies:
        filtered["cookie"] = "; ".join(cookies)
    # Open WebUI accepts the identity only from this loopback reverse proxy.
    filtered["x-active-chat-email"] = identity(actor)
    filtered["x-active-chat-name"] = quote(str(actor.get("username") or actor["user_id"]),safe="")
    filtered["x-active-chat-role"] = "admin" if actor.get("role") == "admin" else "user"
    return filtered


@web.get("/preview/health")
async def health(request: Request):
    if PUBLIC_LOGIN and not PUBLIC_LOGIN.from_edge(request,PUBLIC_LOGIN.chat):
        return Response(status_code=404)
    return {"service":"open-webui-router-preview","router_access":"existing_login"}


@web.get("/_chat/start")
async def public_start(request: Request, state: str):
    if not PUBLIC_LOGIN or not PUBLIC_LOGIN.from_edge(request,PUBLIC_LOGIN.router):
        return Response(status_code=404)
    cookie=request.cookies.get("strata_session")
    if not await router_user(cookie=cookie):
        response = RedirectResponse(PUBLIC_LOGIN.router+"/",status_code=303,headers=PUBLIC_LOGIN.headers())
        return response
    return PUBLIC_LOGIN.claim(state,cookie)


@web.get("/_chat/callback")
async def public_callback(request: Request, state: str, code: str):
    if not PUBLIC_LOGIN or not PUBLIC_LOGIN.from_edge(request,PUBLIC_LOGIN.chat):
        return Response(status_code=404)
    return PUBLIC_LOGIN.exchange(state,code,request.cookies.get(BIND))


@web.get("/preview/stato")
async def router_overview(request: Request):
    if PUBLIC_LOGIN and not PUBLIC_LOGIN.from_edge(request, PUBLIC_LOGIN.chat):
        return Response(status_code=404)
    cookie = PUBLIC_LOGIN.cookie(request) if PUBLIC_LOGIN else request.cookies.get("strata_session")
    if not await router_user(cookie=cookie):
        if PUBLIC_LOGIN:
            return PUBLIC_LOGIN.start()
        return RedirectResponse(LOGIN, status_code=303)
    try:
        response = await http.get(ROUTER + "/api/status", headers={"Cookie": "strata_session=" + cookie}, timeout=6)
        response.raise_for_status()
        state = response.json()
        queue = (state.get("scheduling") or {}).get("queue") or []
        active = state.get("active_profile")
        profile = next((p for p in state.get("profiles", []) if p.get("id") == active), {})
        model_name = profile.get("name") or active or "In attesa"
        states = {"idle": "Pronto", "busy": "In uso", "loading": "Caricamento",
                  "maintenance": "Manutenzione", "unloaded": "In attesa"}
        status = states.get(state.get("state"), "Stato non disponibile")
        active_count = state.get("current_requests", 0)
        slots = state.get("slot_capacity", 0)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return error(503, "router_unavailable", "Stato del router non disponibile.")
    return HTMLResponse(f"""<!doctype html><html lang="it"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="12">
<title>Stato router | Strata</title>
<style>
:root{{color-scheme:light dark;font-family:system-ui,sans-serif}}body{{margin:0}}
main{{margin:10vh auto;max-width:48rem;padding:1.5rem}}nav{{display:flex;gap:1.2rem;align-items:center}}
h1{{font-size:clamp(2rem,5vw,3rem);margin-bottom:0.4rem}}.status{{margin-bottom:2rem}}
dl{{display:grid;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));gap:1rem}}
dl div{{border:1px solid color-mix(in srgb, currentColor 25%, transparent);padding:1rem;border-radius:.75rem}}
dt{{font-size:.875rem}}dd{{margin:.4rem 0 0;font-size:1.8rem;font-weight:650}}
a{{color:inherit;text-underline-offset:.18em}}
</style>
<main><nav><a href="/">Torna alla chat</a><a href="/preview/stato">Aggiorna</a></nav>
<h1>{escape(str(model_name))}</h1><p class="status">{escape(str(status))}</p>
<dl><div><dt>Richieste attive</dt><dd>{escape(str(active_count))}</dd></div>
<div><dt>Slot del modello</dt><dd>{escape(str(slots))}</dd></div>
<div><dt>Richieste in coda</dt><dd>{len(queue)}</dd></div></dl></main></html>""",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


studio_api.install(web, sys.modules[__name__])


@web.api_route("/{path:path}", methods=["GET","HEAD","POST","PUT","PATCH","DELETE","OPTIONS"])
async def front(request: Request, path: str):
    if PUBLIC_LOGIN and not PUBLIC_LOGIN.from_edge(request,PUBLIC_LOGIN.chat):
        return Response(status_code=404)
    # Pyodide runs in an opaque-origin iframe that cannot send the router cookie.
    # Relay only packaged runtime assets. Keep the public edge check above.
    raw_path = request.scope.get("raw_path", b"/")
    if request.method in ("GET", "HEAD") and PYODIDE_RUNTIME.fullmatch(raw_path):
        headers = {name: request.headers[name] for name in ("if-none-match", "if-modified-since")
                   if name in request.headers}
        try:
            asset = httpx.Request(request.method, WEB + raw_path.decode("ascii"), headers=headers)
            response = await http.send(asset, stream=True)
        except httpx.HTTPError:
            return error(503, "webui_unavailable", "La chat si sta avviando.")
        return StreamingResponse(relay(response), status_code=response.status_code,
                                 headers={k: v for k, v in response.headers.items() if k in PYODIDE_HEADERS})
    cookie = PUBLIC_LOGIN.cookie(request) if PUBLIC_LOGIN else request.cookies.get("strata_session")
    actor = await router_user(cookie=cookie)
    if not actor:
        if request.method == "GET" and not path.startswith(("api/", "ws/", "_chat/")):
            if PUBLIC_LOGIN:
                return PUBLIC_LOGIN.start()
            return HTMLResponse(f"""<!doctype html><meta charset=utf-8><title>Chat locale · Strata</title>
<style>body{{margin:12vh auto;max-width:38rem;padding:1.5rem;background:#111827;color:#f8fafc;font:18px system-ui}}a{{color:#99f6e4}}</style>
<h1>Chat locale</h1><p>Accedi al router dalla LAN e riapri la chat nella stessa finestra.</p>
<p><a href="{LOGIN}" target="_blank" rel="noopener">Apri il login del router</a></p>""", status_code=401)
        return error(401,"router_login_required","Accedi al router per aprire la chat.")
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin != (PUBLIC_LOGIN.chat if PUBLIC_LOGIN else PUBLIC):
            return error(403,"invalid_origin","Origine della richiesta non valida.")
    if request.method == "POST" and path in ("api/v1/auths/signin", "api/chat/completions", WEBUI_AUDIO_PATH):
        secret = os.environ.get("CHAT_PROVISION_SECRET")
        if not secret:
            return error(503,"key_setup_unavailable","Attivazione Chat Web momentaneamente indisponibile.")
        try:
            setup = await http.post(MODEL+"/internal/provision",headers={
                "Authorization":"Bearer "+secret, "Cookie":"strata_session="+cookie,
            },timeout=25)
        except httpx.HTTPError:
            return error(503,"key_setup_unavailable","Attivazione Chat Web momentaneamente indisponibile.")
        if setup.status_code != 204:
            return error(503,"key_setup_unavailable","Non riesco ad attivare la chiave Chat Web per il tuo account.")
    url = WEB + raw_path.decode("ascii") + ("?"+request.url.query if request.url.query else "")
    # A raw Request avoids merging the shared client's cookie jar into another user's request.
    upstream_request = httpx.Request(request.method,url,headers=forward_headers(request.headers,actor),
                                    content=request.stream() if request.method not in ("GET","HEAD") else None)
    try:
        response = await http.send(upstream_request, stream=True)
    except httpx.HTTPError:
        return error(503,"webui_unavailable","La chat si sta avviando.")
    reply = StreamingResponse(relay(response),status_code=response.status_code)
    reply.raw_headers = [(k,v) for k,v in response.headers.raw if k.decode().lower() not in HOP]
    if PUBLIC_LOGIN:
        reply.raw_headers = [(k, v+b"; Secure" if k.lower()==b"set-cookie" and b"; secure" not in v.lower() else v)
                             for k,v in reply.raw_headers]
        if path.rstrip("/") == "api/v1/auths/signout":
            PUBLIC_LOGIN.forget(request)
            reply.delete_cookie(SESSION,path="/",secure=True,httponly=True,samesite="lax")
    return reply


@web.websocket("/{path:path}")
async def websocket_front(ws: WebSocket, path: str):
    if PUBLIC_LOGIN and not PUBLIC_LOGIN.from_edge(ws,PUBLIC_LOGIN.chat):
        await ws.close(code=1008)
        return
    cookie = PUBLIC_LOGIN.cookie(ws) if PUBLIC_LOGIN else ws.cookies.get("strata_session")
    actor = await router_user(cookie=cookie)
    if not actor or ws.headers.get("origin") != (PUBLIC_LOGIN.chat if PUBLIC_LOGIN else PUBLIC):
        await ws.close(code=1008)
        return
    sent = forward_headers(ws.headers,actor)
    for k in ("sec-websocket-key","sec-websocket-version","sec-websocket-extensions","sec-websocket-protocol"):
        sent.pop(k,None)
    target = WEB.replace("http://","ws://",1)+"/"+path+("?"+ws.url.query if ws.url.query else "")
    try:
        async with websockets.connect(target, additional_headers=sent, proxy=None,
                                      subprotocols=ws.scope.get("subprotocols") or None, max_size=MAX_JSON) as upstream:
            await ws.accept(subprotocol=upstream.subprotocol)
            async def receive():
                while True:
                    event = await ws.receive()
                    if event["type"]=="websocket.disconnect":
                        return
                    await upstream.send(event.get("text") if event.get("text") is not None else event["bytes"])
            async def send():
                async for value in upstream:
                    if isinstance(value, bytes):
                        await ws.send_bytes(value)
                    else:
                        await ws.send_text(value)
            async def monitor_login():
                while True:
                    await asyncio.sleep(30)
                    if PUBLIC_LOGIN and (not PUBLIC_LOGIN.cookie(ws) or not await router_user(cookie=cookie)):
                        return

            tasks = [asyncio.create_task(receive()),asyncio.create_task(send())]
            if PUBLIC_LOGIN:
                tasks.append(asyncio.create_task(monitor_login()))
            try:
                await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
    except (websockets.WebSocketException, OSError, RuntimeError):
        pass
    try:
        await ws.close()
    except (RuntimeError, WebSocketDisconnect):
        pass


async def relay(response):
    try:
        async for part in response.aiter_raw():
            yield part
    finally:
        # Starlette cancels the stream task when a browser or Studio disconnects.
        with anyio.CancelScope(shield=True):
            await response.aclose()


def connection_verified(request):
    expected = os.environ.get("CHAT_CONNECTION_KEY","")
    auth = request.headers.get("authorization","")
    return bool(expected) and hmac.compare_digest(auth.encode(), ("Bearer "+expected).encode())


def account_id(request):
    try:
        claim = jwt.decode(request.headers.get(LOCAL_HEADER,""), os.environ["CHAT_IDENTITY_SECRET"],
                           algorithms=["HS256"],issuer="open-webui",options={"require":["exp","iat","sub","email"]})
    except (jwt.PyJWTError, KeyError, TypeError):
        return None
    email = claim.get("email")
    match = re.fullmatch(r"router-([1-9]\d*)@"+re.escape(IDENTITY_DOMAIN),email) if isinstance(email,str) else None
    return int(match[1]) if match else None


def static_key(ident):
    folder = os.environ.get("CREDENTIALS_DIRECTORY")
    if not folder or ident is None:
        return None
    try:
        key = (Path(folder)/f"router-key-{ident}").read_text().strip()
    except OSError:
        return None
    return key if TOKEN.fullmatch(key) else None


def account_key(ident):
    return static_key(ident) or (managed.get(ident) if managed and ident is not None else None)


@model.post("/internal/provision")
async def provision(request: Request):
    secret = os.environ.get("CHAT_PROVISION_SECRET","")
    supplied = request.headers.get("authorization","")
    if not secret or not hmac.compare_digest(supplied.encode(),("Bearer "+secret).encode()):
        return error(401,"invalid_connection","Connessione chat non autenticata.")
    cookie = request.cookies.get("strata_session")
    actor = await router_user(cookie=cookie)
    if not actor:
        return error(401,"router_login_required","Accedi al router per aprire la chat.")
    ident = actor["user_id"]
    if static_key(ident):
        return Response(status_code=204)
    if not managed:
        return error(503,"key_setup_unavailable","Archiviazione delle chiavi Chat Web non disponibile.")
    try:
        await managed.ensure(http, ROUTER, ident, cookie)
    except ProvisionError:
        return error(503,"key_setup_unavailable","La chiave Chat Web non è stata attivata.")
    return Response(status_code=204)


async def status_for(key):
    try:
        r = await http.get(ROUTER+"/api/status",headers={"Authorization":"Bearer "+key},timeout=6)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


@model.get("/v1/models")
async def models(request: Request):
    if not connection_verified(request):
        return error(401,"invalid_connection","Connessione chat non autenticata.")
    ident = account_id(request)
    key = account_key(ident)
    label = "Anteprima locale · modello attivo"
    if key and (state := await status_for(key)):
        active = state.get("active_profile")
        if row := next((p for p in state.get("profiles",[]) if p.get("id")==active),None):
            label = f'Anteprima locale · {row.get("name",active)}'
    return {"object":"list","data":[{"id":ALIAS,"name":label,"object":"model","created":0,"owned_by":"strata"}]}


async def send_while_connected(request, downstream):
    """The router may be waiting in FIFO before there are headers to relay."""
    async def disconnected():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    gone = asyncio.create_task(disconnected())
    sending = asyncio.create_task(http.send(downstream, stream=True))
    forwarded = False
    try:
        done, _ = await asyncio.wait((gone, sending), return_when=asyncio.FIRST_COMPLETED)
        if gone in done:
            return None
        response = await sending
        forwarded = True
        return response
    finally:
        gone.cancel()
        if not sending.done():
            sending.cancel()
        await asyncio.gather(gone, sending, return_exceptions=True)
        if not forwarded and not sending.cancelled() and sending.exception() is None:
            await sending.result().aclose()


@model.post("/v1/chat/completions")
async def complete(request: Request):
    if not connection_verified(request):
        return error(401,"invalid_connection","Connessione chat non autenticata.")
    ident = account_id(request)
    key = account_key(ident)
    actor = await router_user(key=key)
    if not actor or actor["user_id"] != ident:
        return error(403,"personal_key_required","La chiave Chat Web manca oppure non è più attiva per questo account.")
    state = await status_for(key)
    if not state or state.get("state") in ("maintenance","unloaded","loading") or state.get("switching_to"):
        return error(503,"router_unavailable","Router in manutenzione o modello in caricamento. Riprova tra poco.")
    active = state.get("active_profile")
    backend = state.get("backend") or {}
    if not active or not backend.get("ready") or backend.get("active_profile") != active:
        return error(503,"model_not_ready","Il modello attivo non è pronto.")
    if not any(p.get("id")==active and p.get("max_parallel",0)>0 for p in state.get("profiles",[])):
        return error(403,"model_forbidden","Il modello attivo non è disponibile per il tuo account.")
    headers = {"Authorization":"Bearer "+key}
    try:
        guard = await http.get(ROUTER+"/api/active-chat",headers=headers,timeout=6)
        if guard.status_code != 200 or guard.json().get("active_only") != 1:
            return error(503,"preview_guard_pending","Anteprima locale. La generazione verrà abilitata quando il router supporterà l'ammissione senza cambi modello.")
        ready = guard.json()
        if not ready.get("ready") or ready.get("active_profile") != active or ready.get("state") == "maintenance":
            return error(409,"resident_changed","Il modello attivo è cambiato. Riprova tra poco.")
        if not ready.get("allowed"):
            return error(403,"model_forbidden","Il modello attivo non è disponibile per il tuo account.")
        body = await request.body()
        if len(body)>MAX_JSON:
            return error(413,"request_too_large","Richiesta troppo grande.")
        payload = await request.json()
        if not isinstance(payload,dict) or payload.get("model") != ALIAS:
            return error(400,"invalid_model","Scegli il modello attivo del router.")
        payload["model"] = active
        headers["X-Strata-Active-Only"] = "1"
        expected = request.headers.get("x-studio-profile")
        if expected and expected != active:
            return error(409,"resident_changed","Il modello attivo è cambiato. Riprova tra poco.")
        downstream = httpx.Request("POST",ROUTER+"/v1/chat/completions",headers=headers,json=payload)
        response = await send_while_connected(request, downstream)
        if response is None:
            return Response(status_code=499)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return error(503,"router_unavailable","Il router non risponde. Riprova tra poco.")
    return StreamingResponse(relay(response),status_code=response.status_code,
                             headers={k:v for k,v in response.headers.items()
                                      if k in {"content-type","retry-after","x-strata-request-id"}})


@model.post(ROUTER_AUDIO_PATH)
async def transcribe(request: Request):
    if not connection_verified(request):
        return error(401, "invalid_connection", "Connessione chat non autenticata.")
    ident = account_id(request)
    key = account_key(ident)
    actor = await router_user(key=key)
    if not actor or actor["user_id"] != ident:
        return error(403, "personal_key_required", "La chiave Chat Web manca oppure non e attiva.")
    content_type = request.headers.get("content-type", "")
    if content_type.split(";", 1)[0].strip().lower() != "multipart/form-data":
        return error(400, "invalid_audio_request", "Carica un file audio multipart.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_JSON:
            return error(413, "request_too_large", "Il file audio supera il limite del router.")
        body.extend(chunk)
    try:
        downstream = httpx.Request("POST", ROUTER + ROUTER_AUDIO_PATH,
            headers={"Authorization": "Bearer " + key, "Content-Type": content_type},
            content=bytes(body), extensions={"timeout": httpx.Timeout(890, connect=5).as_dict()})
        response = await send_while_connected(request, downstream)
        if response is None:
            return Response(status_code=499)
        try:
            await response.aread()
        finally:
            await response.aclose()
    except httpx.HTTPError:
        return error(503, "audio_unavailable", "Trascrizione temporaneamente non disponibile.")
    return Response(content=response.content, status_code=response.status_code,
                    headers={k: v for k, v in response.headers.items()
                             if k in {"content-type", "retry-after", "x-strata-request-id", "x-asr-model"}})
