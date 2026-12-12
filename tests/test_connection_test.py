import base64
import json
import os
import tempfile
import unittest
from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from software_factory.providers.codex_auth import REFRESH_URL
from software_factory.providers.connection_test import (
    credential_text,
    fingerprint,
    mask,
    test_connection,
)
from software_factory.providers.credentials import Credential, CredentialKind, CredentialSource

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
KEY = "sk-ant-api03-abcdefghijkl1234"


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def jwt(payload: dict) -> str:
    return f"{b64({'alg': 'none'})}.{b64(payload)}.assinatura"


def auth_json(exp: float, refresh: str = "r1", account_id: str | None = "acc-1") -> str:
    id_token = jwt(
        {
            "sub": "user-1",
            "email": "a@b.c",
            "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"},
        }
    )
    tokens = {"id_token": id_token, "access_token": jwt({"exp": exp}), "refresh_token": refresh}
    if account_id:
        tokens["account_id"] = account_id
    return json.dumps({"tokens": tokens})


def cred(provider: str, kind: str, value: str, source=CredentialSource.STORE) -> Credential:
    return Credential(provider, CredentialKind(kind), source, value)


FUTURE = NOW.timestamp() + 3600
PAST = NOW.timestamp() - 3600


class ConnectionTestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []

    async def run_test(self, credential: Credential, respond: Callable[[httpx.Request], httpx.Response]):
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return respond(request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await test_connection(credential, http, NOW)

    async def test_claude_api_key_ok(self) -> None:
        result = await self.run_test(cred("claude", "api_key", KEY), lambda r: httpx.Response(200, json={"data": []}))
        self.assertTrue(result.ok)
        self.assertFalse(result.auth_error)
        self.assertEqual(result.provider, "claude")
        self.assertEqual(result.tested_at, NOW)
        (request,) = self.requests
        self.assertEqual(request.url.host, "api.anthropic.com")
        self.assertEqual(request.url.path, "/v1/models")
        self.assertEqual(request.headers["x-api-key"], KEY)
        self.assertEqual(request.headers["anthropic-version"], "2023-06-01")
        self.assertEqual((result.error_code, result.http_status), (None, None))

    async def test_claude_api_key_401_is_auth_error(self) -> None:
        body = {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
        result = await self.run_test(cred("claude", "api_key", KEY), lambda r: httpx.Response(401, json=body))
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_error)
        self.assertEqual(result.message, "HTTP 401: invalid x-api-key")
        self.assertEqual((result.error_code, result.http_status), ("rejected", 401))

    async def test_server_error_is_not_auth_error(self) -> None:
        result = await self.run_test(cred("claude", "api_key", KEY), lambda r: httpx.Response(500, text="boom"))
        self.assertFalse(result.ok)
        self.assertFalse(result.auth_error)
        self.assertEqual(result.message, "HTTP 500")
        self.assertEqual((result.error_code, result.http_status), ("provider_error", 500))

    async def test_network_error_message_is_type_name(self) -> None:
        def fail(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("timeout", request=request)

        result = await self.run_test(cred("claude", "api_key", KEY), fail)
        self.assertFalse(result.ok)
        self.assertFalse(result.auth_error)
        self.assertEqual(result.message, "falha de rede: ConnectTimeout")
        self.assertEqual((result.error_code, result.http_status), ("network", None))

    async def test_claude_account_reads_profile(self) -> None:
        profile = {"account": {"email": "x@y.z", "has_claude_max": True}, "organization": {}}
        token = "sk-ant-oat01-tokentokentoken"
        result = await self.run_test(cred("claude", "account", token), lambda r: httpx.Response(200, json=profile))
        self.assertTrue(result.ok)
        self.assertEqual((result.account, result.plan), ("x@y.z", "max"))
        (request,) = self.requests
        self.assertEqual(request.url.path, "/api/oauth/profile")
        self.assertEqual(request.headers["authorization"], f"Bearer {token}")
        self.assertEqual(request.headers["anthropic-beta"], "oauth-2025-04-20")

    async def test_claude_account_profile_refused_falls_back_to_models(self) -> None:
        responses = [httpx.Response(403, json={"error": {"message": "missing scope"}}), httpx.Response(200, json={"data": []})]
        token = "sk-ant-oat01-tokentokentoken"
        result = await self.run_test(cred("claude", "account", token), lambda r: responses.pop(0))
        self.assertTrue(result.ok)
        self.assertEqual((result.account, result.plan), (None, None))
        self.assertEqual([r.url.path for r in self.requests], ["/api/oauth/profile", "/v1/models"])
        fallback = self.requests[1]
        self.assertEqual(fallback.headers["authorization"], f"Bearer {token}")
        self.assertEqual(fallback.headers["anthropic-beta"], "oauth-2025-04-20")
        # /v1/models recusa (400) requisição sem anthropic-version.
        self.assertEqual(fallback.headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("x-api-key", fallback.headers)
        self.assertEqual((result.error_code, result.http_status), (None, None))

    async def test_claude_account_refused_twice_is_auth_error(self) -> None:
        token = "sk-ant-oat01-tokentokentoken"
        result = await self.run_test(cred("claude", "account", token), lambda r: httpx.Response(401, json={}))
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_error)
        self.assertEqual(len(self.requests), 2)

    async def test_html_403_is_not_auth_error(self) -> None:
        page = httpx.Response(403, text="<html>Just a moment...</html>", headers={"content-type": "text/html"})
        result = await self.run_test(cred("codex", "account", auth_json(FUTURE)), lambda r: page)
        self.assertFalse(result.ok)
        self.assertFalse(result.auth_error)
        self.assertEqual(result.message, "HTTP 403: bloqueado antes do provedor (resposta não JSON)")
        self.assertEqual((result.error_code, result.http_status), ("blocked", 403))

    async def test_codex_api_key_ok(self) -> None:
        result = await self.run_test(cred("codex", "api_key", "sk-proj-abc"), lambda r: httpx.Response(200, json={}))
        self.assertTrue(result.ok)
        (request,) = self.requests
        self.assertEqual(str(request.url), "https://api.openai.com/v1/models")
        self.assertEqual(request.headers["authorization"], "Bearer sk-proj-abc")

    async def test_codex_account_plan_from_id_token(self) -> None:
        result = await self.run_test(cred("codex", "account", auth_json(FUTURE)), lambda r: httpx.Response(200, json={}))
        self.assertTrue(result.ok)
        self.assertEqual((result.account, result.plan), ("a@b.c", "plus"))
        (request,) = self.requests
        self.assertEqual(request.url.host, "chatgpt.com")
        self.assertEqual(request.headers["chatgpt-account-id"], "acc-1")

    async def test_codex_account_401_is_auth_error(self) -> None:
        result = await self.run_test(cred("codex", "account", auth_json(FUTURE)), lambda r: httpx.Response(401, json={}))
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_error)

    async def test_codex_account_expired_access_token_is_not_refreshed(self) -> None:
        result = await self.run_test(cred("codex", "account", auth_json(PAST)), lambda r: httpx.Response(500))
        self.assertEqual(self.requests, [])
        self.assertNotIn(REFRESH_URL, [str(r.url) for r in self.requests])
        self.assertTrue(result.ok)
        self.assertIn("renovado na próxima sessão", result.message or "")
        self.assertEqual(result.plan, "plus")
        self.assertEqual((result.error_code, result.http_status), (None, None))

    async def test_codex_invalid_auth_json(self) -> None:
        result = await self.run_test(cred("codex", "account", "{nope"), lambda r: httpx.Response(200))
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_error)
        self.assertEqual(result.message, "auth.json inválido")
        self.assertEqual((result.error_code, result.http_status), ("rejected", None))
        self.assertEqual(self.requests, [])

    async def test_codex_env_account_reads_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "auth.json")
            with open(path, "w") as f:
                f.write(auth_json(FUTURE))
            credential = cred("codex", "account", path, CredentialSource.ENV)
            self.assertEqual(credential_text(credential), auth_json(FUTURE))
            result = await self.run_test(credential, lambda r: httpx.Response(200, json={}))
        self.assertTrue(result.ok)
        self.assertEqual(result.account, "a@b.c")

    async def test_message_never_contains_secret(self) -> None:
        secret = "custom-secret-value-XYZ987"
        body = {"error": {"message": f"key {secret} is invalid"}}
        result = await self.run_test(cred("codex", "api_key", secret), lambda r: httpx.Response(401, json=body))
        self.assertNotIn(secret, result.message or "")
        self.assertNotIn(secret, repr(result))

    async def test_long_error_message_is_cut(self) -> None:
        body = {"error": {"message": "x" * 1000}}
        result = await self.run_test(cred("claude", "api_key", KEY), lambda r: httpx.Response(400, json=body))
        self.assertEqual(result.message, "HTTP 400: " + "x" * 300)


class MaskFingerprintTests(unittest.TestCase):
    def test_mask_and_fingerprint(self) -> None:
        self.assertEqual(mask(cred("claude", "api_key", KEY)), "••••1234")
        self.assertNotIn("abcdefgh", mask(cred("claude", "api_key", KEY)))
        self.assertEqual(mask(cred("claude", "api_key", "short")), "••••")
        self.assertEqual(mask(cred("claude", "account", "sk-ant-oat01-zzzz9876")), "••••9876")
        self.assertEqual(mask(cred("codex", "account", auth_json(FUTURE))), "auth.json")
        self.assertEqual(
            fingerprint(cred("codex", "account", auth_json(FUTURE, refresh="r1"))),
            fingerprint(cred("codex", "account", auth_json(PAST, refresh="r2"))),
        )
        self.assertNotEqual(fingerprint(cred("claude", "api_key", KEY)), fingerprint(cred("claude", "api_key", KEY + "x")))
        self.assertEqual(len(fingerprint(cred("claude", "api_key", KEY))), 16)
        self.assertNotIn(KEY, fingerprint(cred("claude", "api_key", KEY)))

    def test_codex_fingerprint_falls_back_to_sub(self) -> None:
        a = cred("codex", "account", auth_json(FUTURE, refresh="r1", account_id=None))
        b = cred("codex", "account", auth_json(PAST, refresh="r2", account_id=None))
        self.assertEqual(fingerprint(a), fingerprint(b))


if __name__ == "__main__":
    unittest.main()
