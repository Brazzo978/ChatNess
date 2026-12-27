"""One-use, browser-bound login exchange between the router and chat origins."""
import hashlib
import hmac
from secrets import token_urlsafe
import time
from urllib.parse import urlencode

from starlette.responses import RedirectResponse, Response

BIND = "__Host-strata_chat_bind"
SESSION = "__Host-strata_chat_session"


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


class PublicLogin:
    challenge_age = 120
    ticket_age = 45
    session_age = 43200
    limit = 2048

    def __init__(self, router, chat, peer, edge_secret):
        self.router = router
        self.chat = chat
        self.peer = peer
        self.edge_secret = edge_secret
        self.pending = {}
        self.sessions = {}

    def from_edge(self, connection, origin):
        return bool(
            connection.client and connection.client.host == self.peer
            and connection.headers.get("host") == origin.split("://",1)[1]
            and self.edge_secret
            and hmac.compare_digest(connection.headers.get("x-active-chat-edge","").encode(), self.edge_secret.encode())
        )

    @staticmethod
    def headers():
        return {"Cache-Control":"no-store", "Referrer-Policy":"no-referrer"}

    def prune(self, rows):
        now=time.monotonic()
        for token,(expiration,*_) in list(rows.items()):
            if expiration <= now:
                rows.pop(token,None)

    def start(self):
        self.prune(self.pending)
        if len(self.pending) >= self.limit:
            return Response(status_code=429,headers=self.headers())
        state=token_urlsafe(27)
        self.pending[state]=(time.monotonic()+self.challenge_age,None,None)
        response=RedirectResponse(self.router+"/_chat/start?"+urlencode({"state":state}),
                                  status_code=303,headers=self.headers())
        response.set_cookie(BIND,state,path="/",httponly=True,secure=True,samesite="lax",max_age=self.challenge_age)
        return response

    def claim(self, state, router_cookie):
        self.prune(self.pending)
        pending=self.pending.get(state)
        if not pending or pending[1] is not None:
            return Response(status_code=400,headers=self.headers())
        ticket=token_urlsafe(32)
        self.pending[state]=(time.monotonic()+self.ticket_age,digest(ticket),router_cookie)
        return RedirectResponse(self.chat+"/_chat/callback?"+urlencode({"state":state,"code":ticket}),
                                status_code=303,headers=self.headers())

    def exchange(self, state, code, bind):
        self.prune(self.pending)
        self.prune(self.sessions)
        entry=self.pending.get(state)
        if (not entry or not code or not bind or not code.isascii() or not bind.isascii()
                or not hmac.compare_digest(state.encode(),bind.encode())
                or not entry[1] or not hmac.compare_digest(entry[1],digest(code))):
            return Response(status_code=400,headers=self.headers())
        if len(self.sessions)>=self.limit:
            return Response(status_code=429,headers=self.headers())
        self.pending.pop(state)
        raw=token_urlsafe(32)
        self.sessions[digest(raw)]=(time.monotonic()+self.session_age,entry[2])
        response=RedirectResponse("/",status_code=303,headers=self.headers())
        response.delete_cookie(BIND,path="/",secure=True,httponly=True,samesite="lax")
        response.set_cookie(SESSION,raw,path="/",secure=True,httponly=True,samesite="lax",max_age=self.session_age)
        return response

    def cookie(self, request):
        self.prune(self.sessions)
        token=request.cookies.get(SESSION)
        if token and token.isascii():
            row=self.sessions.get(digest(token))
            if row:
                return row[1]
        return None

    def forget(self, request):
        token=request.cookies.get(SESSION)
        if token and token.isascii():
            self.sessions.pop(digest(token),None)
