import json
import unittest

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from software_factory.http_auth import (
    SESSION_TTL_SECONDS,
    auth_dependency,
    build_session_router,
    make_session_cookie,
    valid_session_cookie,
)

TOKEN = "t" * 32
NOW = 1_800_000_000.0
BEARER = {"Authorization": f"Bearer {TOKEN}"}


class CookieTest(unittest.TestCase):
    def test_cookie_roundtrip(self):
        value = make_session_cookie(TOKEN, NOW)
        self.assertTrue(valid_session_cookie(TOKEN, value, NOW + SESSION_TTL_SECONDS - 1))
        self.assertFalse(valid_session_cookie(TOKEN, value, NOW + SESSION_TTL_SECONDS))
        self.assertNotIn(TOKEN, value)

    def test_cookie_de_outro_token_invalido(self):
        self.assertFalse(valid_session_cookie("u" * 32, make_session_cookie(TOKEN, NOW), NOW))

    def test_cookie_lixo_invalido(self):
        for value in (None, "", "abc", "x.y", "1.", ".abc", f"{int(NOW) + 10}.{'0' * 64}", "1e9.abc"):
            with self.subTest(value=value):
                self.assertFalse(valid_session_cookie(TOKEN, value, NOW))


class AppTestCase(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        clock = lambda: self.now  # noqa: E731
        app = FastAPI()
        app.include_router(build_session_router(TOKEN, clock=clock))
        guard = [Depends(auth_dependency(TOKEN, clock=clock))]

        @app.get("/api/x", dependencies=guard)
        def get_x():
            return {"ok": True}

        @app.post("/api/x", dependencies=guard)
        def post_x():
            return {"ok": True}

        self.client = TestClient(app, base_url="http://localhost")

    def login(self):
        r = self.client.post("/api/session", json={"token": TOKEN})
        self.assertEqual(r.status_code, 204)


class SessionRouteTest(AppTestCase):
    def test_login_grava_cookie_httponly(self):
        r = self.client.post("/api/session", json={"token": TOKEN})
        self.assertEqual(r.status_code, 204)
        header = r.headers["set-cookie"].lower()
        for part in ("factory_session=", "httponly", "samesite=strict", "path=/", f"max-age={SESSION_TTL_SECONDS}"):
            self.assertIn(part, header)
        self.assertNotIn(TOKEN.lower(), header)

    def test_login_token_errado_401(self):
        r = self.client.post("/api/session", json={"token": "x" * 32})
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("set-cookie", r.headers)

    def test_login_corpo_invalido_400_sem_eco(self):
        corpos = (
            b"nao-json",
            b"[]",
            b"{}",
            b'{"token": 1}',
            json.dumps([TOKEN]).encode(),
            json.dumps({"tok": TOKEN}).encode(),
        )
        for body in corpos:
            with self.subTest(body=body):
                r = self.client.post("/api/session", content=body, headers={"content-type": "application/json"})
                self.assertEqual(r.status_code, 400)
                self.assertNotIn(TOKEN, r.text)
                self.assertIn("corpo inválido", r.text)

    def test_get_session(self):
        self.assertEqual(self.client.get("/api/session").status_code, 401)
        self.login()
        self.assertEqual(self.client.get("/api/session").status_code, 204)

    def test_get_session_com_bearer(self):
        self.assertEqual(self.client.get("/api/session", headers=BEARER).status_code, 204)

    def test_logout_apaga_cookie(self):
        self.login()
        r = self.client.delete("/api/session")
        self.assertEqual(r.status_code, 204)
        self.assertIn("max-age=0", r.headers["set-cookie"].lower())
        self.assertEqual(self.client.get("/api/session").status_code, 401)

    def test_cookie_expira(self):
        self.login()
        self.assertEqual(self.client.get("/api/x").status_code, 200)
        self.now += SESSION_TTL_SECONDS
        self.assertEqual(self.client.get("/api/x").status_code, 401)


class AuthDependencyTest(AppTestCase):
    def test_bearer_ok(self):
        self.assertEqual(self.client.get("/api/x", headers=BEARER).status_code, 200)
        self.assertEqual(self.client.post("/api/x", headers=BEARER).status_code, 200)

    def test_sem_credencial_401(self):
        r = self.client.get("/api/x")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.headers["www-authenticate"], "Bearer")

    def test_cookie_get_ok(self):
        self.login()
        self.assertEqual(self.client.get("/api/x").status_code, 200)

    def test_cookie_post_exige_csrf(self):
        self.login()
        self.assertEqual(self.client.post("/api/x").status_code, 403)
        self.assertEqual(self.client.post("/api/x", headers={"X-Factory-UI": "1"}).status_code, 200)

    def test_bearer_errado_com_cookie_valido_ok(self):
        self.login()
        r = self.client.get("/api/x", headers={"Authorization": "Bearer errado"})
        self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main()
