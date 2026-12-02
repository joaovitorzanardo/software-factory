import asyncio
import base64
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

import httpx
from temporalio.exceptions import ApplicationError

from cryptography.fernet import Fernet

from software_factory.providers.codex_auth import (
    CLIENT_ID,
    REFRESH_URL,
    CodexAuthFile,
    StoredCodexAuth,
    validate_codex_account,
)
from software_factory.providers.config_store import ProviderStore
from software_factory.providers.credentials import CredentialKind
from software_factory.providers.secrets import SecretBox

NOW = 1_800_000_000.0


def jwt(exp: int | None) -> str:
    def b64(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    payload = {} if exp is None else {"exp": exp}
    return f"{b64({'alg': 'none'})}.{b64(payload)}.assinatura"


def auth_text(exp: int | None, refresh: str = "rt-old", last_refresh: str = "2026-12-01T00:00:00Z"):
    return json.dumps(
        {
            "auth_mode": "chatgpt",
            "tokens": {
                "id_token": "id-old",
                "access_token": jwt(exp),
                "refresh_token": refresh,
                "account_id": "acc",
            },
            "last_refresh": last_refresh,
        }
    )


class CodexAuthFileTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "auth.json"
        self.requests: list[httpx.Request] = []
        self.status = 200

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        # Cede o loop: sem isso a primeira chamada termina antes da segunda começar.
        await asyncio.sleep(0.01)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "x"})
        return httpx.Response(
            200,
            json={
                "id_token": "id-new",
                "access_token": jwt(int(NOW) + 36000),
                "refresh_token": "rt-new",
            },
        )

    def auth(self, text: str) -> CodexAuthFile:
        self.path.write_text(text)
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        self.addAsyncCleanup(http.aclose)
        return CodexAuthFile(self.path, http=http, now=lambda: NOW)

    async def test_fresh_token_is_not_refreshed(self):
        text = auth_text(int(NOW) + 7200)
        auth = self.auth(text)
        self.assertEqual(await auth.current_text(), text)
        self.assertEqual(self.requests, [])

    async def test_token_without_exp_is_not_refreshed(self):
        text = auth_text(None)
        auth = self.auth(text)
        self.assertEqual(await auth.current_text(), text)
        self.assertEqual(self.requests, [])

    async def test_near_expiry_refreshes_and_persists(self):
        auth = self.auth(auth_text(int(NOW) + 1800))
        text = await auth.current_text()
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(str(request.url), REFRESH_URL)
        self.assertEqual(
            json.loads(request.content),
            {"grant_type": "refresh_token", "client_id": CLIENT_ID, "refresh_token": "rt-old"},
        )
        saved = json.loads(self.path.read_text())
        self.assertEqual(json.loads(text), saved)
        self.assertEqual(saved["tokens"]["refresh_token"], "rt-new")
        self.assertEqual(saved["tokens"]["id_token"], "id-new")
        self.assertEqual(saved["tokens"]["account_id"], "acc")
        self.assertEqual(saved["auth_mode"], "chatgpt")
        self.assertRegex(saved["last_refresh"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")
        self.assertNotEqual(saved["last_refresh"], "2026-12-01T00:00:00Z")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    async def test_concurrent_current_text_refreshes_once(self):
        auth = self.auth(auth_text(int(NOW) + 1800))
        first, second = await asyncio.gather(auth.current_text(), auth.current_text())
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(first, second)

    async def test_refresh_4xx_is_non_retryable(self):
        text = auth_text(int(NOW) + 1800)
        auth = self.auth(text)
        self.status = 400
        with self.assertRaises(ApplicationError) as ctx:
            await auth.current_text()
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("HTTP 400", str(ctx.exception))
        self.assertIn("codex login", str(ctx.exception))
        self.assertEqual(self.path.read_text(), text)

    async def test_refresh_5xx_is_retryable(self):
        auth = self.auth(auth_text(int(NOW) + 1800))
        self.status = 503
        with self.assertRaises(ApplicationError) as ctx:
            await auth.current_text()
        self.assertFalse(ctx.exception.non_retryable)

    async def test_network_error_is_retryable(self):
        def boom(request):
            raise httpx.ConnectError("sem rede")

        self.path.write_text(auth_text(int(NOW) + 1800))
        http = httpx.AsyncClient(transport=httpx.MockTransport(boom))
        self.addAsyncCleanup(http.aclose)
        auth = CodexAuthFile(self.path, http=http, now=lambda: NOW)
        with self.assertRaises(ApplicationError) as ctx:
            await auth.current_text()
        self.assertFalse(ctx.exception.non_retryable)

    async def test_write_back_newer_file(self):
        auth = self.auth(auth_text(int(NOW) + 7200, last_refresh="2026-12-01T00:00:00Z"))
        newer = auth_text(int(NOW) + 9000, refresh="rt-sessao", last_refresh="2026-12-02T00:00:00Z")
        await auth.write_back(newer)
        self.assertEqual(self.path.read_text(), newer)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    async def test_write_back_ignores_older_file(self):
        current = auth_text(int(NOW) + 7200, last_refresh="2026-12-02T00:00:00Z")
        auth = self.auth(current)
        await auth.write_back(auth_text(int(NOW), last_refresh="2026-12-01T00:00:00Z"))
        self.assertEqual(self.path.read_text(), current)

    async def test_write_back_ignores_garbage(self):
        current = auth_text(int(NOW) + 7200)
        auth = self.auth(current)
        await auth.write_back("não é json")
        await auth.write_back(json.dumps({"tokens": {}, "last_refresh": "2027-01-01T00:00:00Z"}))
        self.assertEqual(self.path.read_text(), current)


class StoredCodexAuthTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        box = SecretBox(Fernet.generate_key().decode())
        self.store = ProviderStore(str(Path(self.tmp.name) / "p.db"), box)

    def auth(self, text: str | None, handler=None) -> StoredCodexAuth:
        if text is not None:
            self.store.set_credential("codex", CredentialKind.ACCOUNT, text)

        def ok(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "id_token": "id-new",
                    "access_token": jwt(int(NOW) + 36000),
                    "refresh_token": "rt-new",
                },
            )

        http = httpx.AsyncClient(transport=httpx.MockTransport(handler or ok))
        self.addAsyncCleanup(http.aclose)
        return StoredCodexAuth(self.store, http=http, now=lambda: NOW)

    def value(self) -> str:
        return self.store.get_credential("codex").value

    async def test_stored_refreshes_and_saves_encrypted(self):
        auth = self.auth(auth_text(int(NOW) + 600))
        text = await auth.current_text()
        self.assertEqual(json.loads(text)["tokens"]["refresh_token"], "rt-new")
        self.assertEqual(json.loads(self.value())["tokens"]["refresh_token"], "rt-new")
        raw = b"".join(p.read_bytes() for p in Path(self.tmp.name).glob("p.db*"))
        self.assertNotIn(b"rt-new", raw)

    async def test_stored_write_back_newer(self):
        auth = self.auth(auth_text(int(NOW) + 7200))
        newer = auth_text(int(NOW) + 9000, refresh="rt-sessao", last_refresh="2026-12-02T00:00:00Z")
        await auth.write_back(newer)
        self.assertEqual(self.value(), newer)

    async def test_stored_write_back_older_ignored(self):
        current = auth_text(int(NOW) + 7200, last_refresh="2026-12-02T00:00:00Z")
        auth = self.auth(current)
        await auth.write_back(auth_text(int(NOW), last_refresh="2026-12-01T00:00:00Z"))
        self.assertEqual(self.value(), current)

    async def test_stored_write_back_after_switch_to_api_key(self):
        auth = self.auth(auth_text(int(NOW) + 7200))
        await auth.current_text()
        self.store.set_credential("codex", CredentialKind.API_KEY, "sk-proj-x")
        await auth.write_back(auth_text(int(NOW), refresh="rt-s", last_refresh="2026-12-02T00:00:00Z"))
        credential = self.store.get_credential("codex")
        self.assertEqual(credential.kind, CredentialKind.API_KEY)
        self.assertEqual(credential.value, "sk-proj-x")

    async def test_stored_write_back_after_switch_to_other_account(self):
        auth = self.auth(auth_text(int(NOW) + 7200))
        await auth.current_text()
        other = json.loads(auth_text(int(NOW) + 7200, refresh="rt-b"))
        other["tokens"]["account_id"] = "outra"
        self.store.set_credential("codex", CredentialKind.ACCOUNT, json.dumps(other))
        await auth.write_back(auth_text(int(NOW), refresh="rt-s", last_refresh="2026-12-02T00:00:00Z"))
        self.assertEqual(json.loads(self.value())["tokens"]["refresh_token"], "rt-b")

    async def test_stored_write_back_other_account_without_account_id(self):
        def no_id(refresh: str) -> str:
            data = json.loads(auth_text(int(NOW) + 7200, refresh=refresh))
            del data["tokens"]["account_id"]
            return json.dumps(data)

        auth = self.auth(no_id("rt-a"))
        await auth.current_text()
        self.store.set_credential("codex", CredentialKind.ACCOUNT, no_id("rt-b"))
        newer = json.loads(no_id("rt-s"))
        newer["last_refresh"] = "2026-12-02T00:00:00Z"
        await auth.write_back(json.dumps(newer))
        self.assertEqual(json.loads(self.value())["tokens"]["refresh_token"], "rt-b")

    async def test_stored_write_back_after_delete(self):
        auth = self.auth(auth_text(int(NOW) + 7200))
        await auth.current_text()
        self.store.delete_credential("codex")
        await auth.write_back(auth_text(int(NOW), refresh="rt-s", last_refresh="2026-12-02T00:00:00Z"))
        self.assertIsNone(self.store.get_credential("codex"))

    async def test_stored_without_account_fails(self):
        auth = self.auth(None)
        with self.assertRaises(ApplicationError) as ctx:
            await auth.current_text()
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(ctx.exception.type, "ProviderNotConfigured")
        self.store.set_credential("codex", CredentialKind.API_KEY, "sk-proj-x")
        with self.assertRaises(ApplicationError) as ctx:
            await auth.current_text()
        self.assertEqual(ctx.exception.type, "ProviderNotConfigured")

    def test_validate_codex_account(self):
        for bad in ("{}", "[]", "x", json.dumps({"tokens": {"access_token": "a"}})):
            with self.assertRaises(ValueError):
                validate_codex_account(bad)
        self.assertIsNone(validate_codex_account(auth_text(None)))


if __name__ == "__main__":
    unittest.main()
