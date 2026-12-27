from types import SimpleNamespace
import unittest
from urllib.parse import parse_qs,urlsplit

from public_login import BIND, SESSION, PublicLogin


class TestPublicLogin(unittest.TestCase):
    def setUp(self):
        self.auth=PublicLogin("https://router.example","https://chat.example","192.0.2.1","edge-secret")

    def tokens(self):
        start=self.auth.start()
        self.assertIn("HttpOnly",start.headers["set-cookie"])
        self.assertIn("Secure",start.headers["set-cookie"])
        state=parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        login=self.auth.claim(state,"raw-router-session")
        code=parse_qs(urlsplit(login.headers["location"]).query)["code"][0]
        return state,code

    def test_browser_binding_and_one_use(self):
        state,code=self.tokens()
        self.assertEqual(self.auth.exchange(state,code,"unrelated").status_code,400)
        response=self.auth.exchange(state,code,state)
        self.assertEqual(response.status_code,303)
        encoded=[v.decode() for k,v in response.raw_headers if k==b"set-cookie" and v.startswith(SESSION.encode())][0]
        self.assertNotIn("raw-router-session",encoded)
        token=encoded.split(";",1)[0].split("=",1)[1]
        browser=SimpleNamespace(cookies={SESSION:token})
        self.assertEqual(self.auth.cookie(browser),"raw-router-session")
        self.auth.forget(browser)
        self.assertIsNone(self.auth.cookie(browser))
        self.assertEqual(self.auth.exchange(state,code,state).status_code,400)

    def test_expired_ticket(self):
        state,code=self.tokens()
        _,fingerprint,session=self.auth.pending[state]
        self.auth.pending[state]=(0,fingerprint,session)
        self.assertEqual(self.auth.exchange(state,code,state).status_code,400)

    def test_unauthorized_edge_rejected(self):
        r=SimpleNamespace(client=SimpleNamespace(host="192.0.2.1"),headers={"host":"chat.example","x-active-chat-edge":"edge-secret"})
        self.assertTrue(self.auth.from_edge(r,"https://chat.example"))
        self.assertFalse(self.auth.from_edge(r,"https://router.example"))
        r.client.host="192.0.2.2"
        self.assertFalse(self.auth.from_edge(r,"https://chat.example"))

    def test_router_cookie_held_on_server(self):
        state,code=self.tokens()
        self.assertNotIn("raw-router-session",state)
        self.assertNotIn("raw-router-session",code)
        self.assertEqual(self.auth.claim(state,"another").status_code,400)
