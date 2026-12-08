import asyncio
import base64
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from software_factory.api import create_private_app
from software_factory.config import Settings
from software_factory.orchestration.token_store import TokenStore
from software_factory.providers.config_store import ProviderStore
from software_factory.providers.connection_test import (
    ANTHROPIC_MODELS_URL,
    ANTHROPIC_PROFILE_URL,
    CHATGPT_USAGE_URL,
)
from software_factory.providers.credentials import EnvCredentials
from software_factory.providers.http_api import ProvidersBackend
from software_factory.providers.limit_store import ProviderLimitStore
from software_factory.providers.registry import ProviderRegistry
from software_factory.providers.secrets import SecretBox
from software_factory.providers.signin import PendingSignIns
from software_factory.providers.signin_claude import CLAUDE_TOKEN_URL
from software_factory.providers.signin_codex import (
    DEVICE_TOKEN_URL,
    DEVICE_USERCODE_URL,
    EXCHANGE_URL,
)
from software_factory.providers.test_store import ProviderTestStore
from tests.test_webhook import FakeTemporalClient

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
START = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
CLAUDE_SECRET = "sk-ant-oat-secretsecretsecret"
DEVICE_ID = "device-auth-secret"
AUTH_CODE = "authorization-code-secret"
VERIFIER = "device-verifier-secret"
REFRESH = "refresh-token-secret"
ACCESS = "access-token-secret"


def jwt(claims: dict) -> str:
    part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{part}.s"


ID_TOKEN = jwt({"email": "c@d.e", "https://api.openai.com/auth": {"chatgpt_account_id": "acc-1"}})


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: int) -> None:
        self.now += timedelta(**kwargs)


class FakeFlow:
    provider = "codex"

    def __init__(self, expires_at: datetime) -> None:
        self.expires_at = expires_at

    def describe(self) -> dict:
        return {}


class SignInApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "token_usage.db")
        self.key = Fernet.generate_key().decode()
        self.clock = Clock()
        self.routes: dict[str, list[httpx.Response]] = {}
        self.requests: list[httpx.Request] = []
        self.on_request = None

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.on_request is not None:
            await self.on_request(request)
        url = str(request.url).split("?")[0]
        return self.routes[url].pop(0)

    def calls(self, url: str) -> int:
        return sum(1 for r in self.requests if str(r.url).split("?")[0] == url)

    def client(self, env: EnvCredentials | None = None, key: str | None = "default") -> TestClient:
        key = self.key if key == "default" else key
        store = ProviderStore(self.path, SecretBox(key) if key else None)
        self.registry = ProviderRegistry(env or EnvCredentials(), store, "/repo", "gpt-x")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        self.signins = PendingSignIns(clock=self.clock)
        self.backend = ProvidersBackend(
            self.registry,
            ProviderTestStore(self.path),
            TokenStore(self.path),
            ProviderLimitStore(self.path),
            self.http,
            clock=self.clock,
            signins=self.signins,
        )
        settings = Settings(linear_webhook_secret="s", api_token=TOKEN)
        app = create_private_app(settings, temporal_client=FakeTemporalClient(), providers_backend=self.backend)
        return TestClient(app)

    def respond(self, url: str, *responses: httpx.Response) -> None:
        self.routes.setdefault(url, []).extend(responses)

    def providers(self, client: TestClient) -> dict[str, dict]:
        return {p["id"]: p for p in client.get("/api/providers", headers=AUTH).json()["providers"]}

    # --- Claude ---

    def start_claude(self, client: TestClient) -> tuple[str, str]:
        response = client.post("/api/providers/claude/signin", headers=AUTH)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        state = parse_qs(urlparse(body["url"]).query)["state"][0]
        return body["signin_id"], state

    def claude_ok(self) -> None:
        self.respond(CLAUDE_TOKEN_URL, httpx.Response(200, json={"access_token": CLAUDE_SECRET, "expires_in": 3600}))
        self.respond(
            ANTHROPIC_PROFILE_URL,
            httpx.Response(200, json={"account": {"email": "a@b.c", "has_claude_max": True}}),
        )

    def test_claude_signin_start(self) -> None:
        client = self.client()
        response = client.post("/api/providers/claude/signin", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["method"], "oauth_code")
        self.assertIn("claude.", body["url"])
        self.assertTrue(body["signin_id"])
        self.assertEqual(body["expires_at"], (START + timedelta(minutes=10)).isoformat())
        self.assertEqual(self.requests, [])

    def test_claude_code_connects_and_lists(self) -> None:
        client = self.client()
        signin_id, state = self.start_claude(client)
        self.claude_ok()
        response = client.post(
            f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f" abc#{state}\n"}
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["state"], "connected")
        self.assertEqual(body["provider"]["status"], "connected")
        self.assertEqual(body["provider"]["account"], "a@b.c")
        self.assertEqual(body["provider"]["plan"], "max")
        expected = (START + timedelta(seconds=3600)).isoformat()
        self.assertEqual(body["provider"]["expires_at"], expected)
        listed = self.providers(client)["claude"]
        self.assertEqual(listed["auth_method"], "account")
        self.assertEqual(listed["expires_at"], expected)
        self.assertEqual(self.registry.credential("claude").value, CLAUDE_SECRET)
        self.assertIsNone(body["error"])

    def test_claude_invalid_code_400_keeps_pending(self) -> None:
        client = self.client()
        signin_id, state = self.start_claude(client)
        self.respond(CLAUDE_TOKEN_URL, httpx.Response(400, json={"error": "invalid_grant"}))
        response = client.post(
            f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"abc#{state}"}
        )
        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertEqual((detail["state"], detail["error"]), ("pending", "invalid_code"))
        self.assertEqual(response.json()["error"], "invalid_code")
        self.assertTrue(detail["message"])
        got = client.get(f"/api/providers/claude/signin/{signin_id}", headers=AUTH)
        self.assertEqual(got.json()["state"], "pending")

    def test_claude_provider_unavailable_502_keeps_pending(self) -> None:
        client = self.client()
        signin_id, state = self.start_claude(client)
        self.respond(CLAUDE_TOKEN_URL, httpx.Response(503, text="boom"))
        response = client.post(
            f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"abc#{state}"}
        )
        self.assertEqual(response.status_code, 502)
        self.assertIn("HTTP 503", response.json()["detail"])
        self.assertEqual(response.json()["error"], "provider_unavailable")
        self.assertNotIn("boom", response.text)
        got = client.get(f"/api/providers/claude/signin/{signin_id}", headers=AUTH)
        self.assertEqual(got.json()["state"], "pending")

    def test_codex_start_unavailable_502(self) -> None:
        client = self.client()
        self.respond(DEVICE_USERCODE_URL, httpx.Response(500))
        response = client.post("/api/providers/codex/signin", headers=AUTH)
        self.assertEqual(response.status_code, 502)
        self.assertIn("HTTP 500", response.json()["detail"])
        self.assertEqual(response.json()["error"], "provider_unavailable")

    def test_codex_start_404_says_device_code_disabled(self) -> None:
        client = self.client()
        self.respond(DEVICE_USERCODE_URL, httpx.Response(404, text="corpo-secreto"))
        response = client.post("/api/providers/codex/signin", headers=AUTH)
        self.assertEqual(response.status_code, 502)
        self.assertIn("não habilitado", response.json()["detail"])
        self.assertNotIn("corpo-secreto", response.text)

    def test_connection_test_crash_keeps_connected_and_outcome(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        self.codex_approved()

        def boom(_test):
            raise RuntimeError("falha no registro")

        self.backend.tests.record = boom  # type: ignore[method-assign]
        first = self.get(client, "codex", signin_id)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["state"], "connected")
        sent = len(self.requests)
        self.clock.advance(minutes=1)
        again = self.get(client, "codex", signin_id)
        self.assertEqual(again.json()["state"], "connected")
        self.assertEqual(len(self.requests), sent)

    def test_claude_code_on_codex_404(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        response = client.post(
            f"/api/providers/codex/signin/{signin_id}/code", headers=AUTH, json={"code": "abc#def"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "code_not_supported")

    def test_code_body_422_without_echo(self) -> None:
        client = self.client()
        signin_id, _ = self.start_claude(client)
        url = f"/api/providers/claude/signin/{signin_id}/code"
        for body in ({"code": 123}, "texto-secreto", {"code": ""}, {"code": "  "}):
            response = client.post(url, headers=AUTH, json=body)
            self.assertEqual(response.status_code, 422, body)
            self.assertNotIn("123", response.text)
            self.assertNotIn("texto-secreto", response.text)

    def test_signin_replaces_api_key(self) -> None:
        client = self.client()
        put = client.put(
            "/api/providers/claude/credential", headers=AUTH, json={"kind": "api_key", "value": "sk-ant-api03-xxxxxxxx1234"}
        )
        self.assertEqual(put.status_code, 200)
        self.assertEqual(self.providers(client)["claude"]["auth_method"], "api_key")
        signin_id, state = self.start_claude(client)
        self.claude_ok()
        client.post(f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"abc#{state}"})
        self.assertEqual(self.providers(client)["claude"]["auth_method"], "account")

    def test_env_credential_409_before_provider_call(self) -> None:
        client = self.client(EnvCredentials(claude_code_oauth_token="env-token"))
        response = client.post("/api/providers/claude/signin", headers=AUTH)
        self.assertEqual(response.status_code, 409)
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", response.text)
        self.assertEqual(response.json()["error"], "env_managed")
        codex = self.client(EnvCredentials(codex_api_key="k"))
        self.assertEqual(codex.post("/api/providers/codex/signin", headers=AUTH).status_code, 409)
        self.assertEqual(self.requests, [])

    def test_without_master_key_503(self) -> None:
        client = self.client(key=None)
        for provider in ("claude", "codex"):
            response = client.post(f"/api/providers/{provider}/signin", headers=AUTH)
            self.assertEqual((response.status_code, response.json()["error"]), (503, "master_key_missing"))
        self.assertEqual(self.requests, [])

    # --- Codex ---

    def start_codex(self, client: TestClient, interval: str = "5") -> tuple[str, dict]:
        self.respond(
            DEVICE_USERCODE_URL,
            httpx.Response(200, json={"device_auth_id": DEVICE_ID, "user_code": "ABCD-1234", "interval": interval}),
        )
        response = client.post("/api/providers/codex/signin", headers=AUTH)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        return body["signin_id"], body

    def codex_approved(self) -> None:
        self.respond(
            DEVICE_TOKEN_URL,
            httpx.Response(200, json={"authorization_code": AUTH_CODE, "code_verifier": VERIFIER, "code_challenge": "c"}),
        )
        self.respond(
            EXCHANGE_URL,
            httpx.Response(200, json={"id_token": ID_TOKEN, "access_token": ACCESS, "refresh_token": REFRESH}),
        )
        self.respond(CHATGPT_USAGE_URL, httpx.Response(200, json={"plan_type": "plus"}))

    def get(self, client: TestClient, provider: str, signin_id: str) -> httpx.Response:
        return client.get(f"/api/providers/{provider}/signin/{signin_id}", headers=AUTH)

    def test_codex_device_flow(self) -> None:
        client = self.client()
        signin_id, started = self.start_codex(client)
        self.assertEqual(started["method"], "device_code")
        self.assertEqual(started["user_code"], "ABCD-1234")
        self.assertEqual(started["interval"], 5)
        self.respond(DEVICE_TOKEN_URL, httpx.Response(403, json={}))
        self.assertEqual(self.get(client, "codex", signin_id).json()["state"], "pending")
        self.clock.advance(seconds=5)
        self.codex_approved()
        body = self.get(client, "codex", signin_id).json()
        self.assertEqual(body["state"], "connected", body)
        self.assertEqual(body["provider"]["status"], "connected")
        self.assertIsNone(body["provider"]["expires_at"])
        self.assertEqual(body["provider"]["auth_method"], "account")
        self.assertEqual(body["provider"]["account"], "c@d.e")
        saved = json.loads(self.registry.credential("codex").value)
        self.assertEqual(saved["tokens"]["refresh_token"], REFRESH)

    def test_codex_poll_faster_than_interval_does_not_call(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        self.respond(DEVICE_TOKEN_URL, httpx.Response(403, json={}))
        self.get(client, "codex", signin_id)
        self.get(client, "codex", signin_id)
        self.assertEqual(self.calls(DEVICE_TOKEN_URL), 1)

    def test_codex_denied_and_expired_are_distinct(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        self.respond(DEVICE_TOKEN_URL, httpx.Response(400, json={"error": "access_denied"}))
        denied = self.get(client, "codex", signin_id).json()
        self.assertEqual((denied["state"], denied["error"]), ("denied", "denied"))

        signin_id, _ = self.start_codex(client)
        self.respond(DEVICE_TOKEN_URL, httpx.Response(400, json={"error": "expired_token"}))
        expired = self.get(client, "codex", signin_id).json()
        self.assertEqual((expired["state"], expired["error"]), ("expired", "expired"))

        signin_id, _ = self.start_codex(client)
        before = self.calls(DEVICE_TOKEN_URL)
        self.clock.advance(minutes=16)
        self.assertEqual(self.get(client, "codex", signin_id).json()["state"], "expired")
        self.assertEqual(self.calls(DEVICE_TOKEN_URL), before)

    def test_codex_failed_status_has_provider_error(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        self.respond(DEVICE_TOKEN_URL, httpx.Response(400, json={"error": "invalid_request"}))
        body = self.get(client, "codex", signin_id).json()
        self.assertEqual((body["state"], body["error"]), ("failed", "provider_error"))

    def test_repeat_get_after_connected_does_not_save_again(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        self.codex_approved()
        self.assertEqual(self.get(client, "codex", signin_id).json()["state"], "connected")
        with closing(sqlite3.connect(self.path)) as db:
            stamp = db.execute("SELECT updated_at FROM provider_credentials WHERE provider='codex'").fetchone()
        sent = len(self.requests)
        self.clock.advance(minutes=1)
        again = self.get(client, "codex", signin_id).json()
        self.assertEqual(again["state"], "connected")
        self.assertEqual(len(self.requests), sent)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(
                db.execute("SELECT updated_at FROM provider_credentials WHERE provider='codex'").fetchone(), stamp
            )

    def test_denied_repeat_does_not_call_again(self) -> None:
        client = self.client()
        signin_id, _ = self.start_codex(client)
        self.respond(DEVICE_TOKEN_URL, httpx.Response(400, json={"error": "access_denied"}))
        self.get(client, "codex", signin_id)
        self.clock.advance(minutes=1)
        self.assertEqual(self.get(client, "codex", signin_id).json()["state"], "denied")
        self.assertEqual(self.calls(DEVICE_TOKEN_URL), 1)

    def test_concurrent_codex_polls_call_provider_once_by_interval(self) -> None:
        client = self.client()

        async def slow(request: httpx.Request) -> None:
            if str(request.url) == DEVICE_TOKEN_URL:
                await asyncio.sleep(0.2)

        with client:
            signin_id, _ = self.start_codex(client)
            self.clock.advance(seconds=5)
            self.respond(DEVICE_TOKEN_URL, httpx.Response(403, json={}))
            self.on_request = slow
            states: list[str] = []

            def poll() -> None:
                states.append(self.get(client, "codex", signin_id).json()["state"])

            threads = [threading.Thread(target=poll) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(states, ["pending", "pending"])
        self.assertEqual(self.calls(DEVICE_TOKEN_URL), 1)

    def test_concurrent_code_submissions_serialized_by_lock(self) -> None:
        # Só há uma resposta de token na fila: sem o lock por fluxo, o segundo POST chamaria o
        # provedor de novo e estouraria a fila vazia.
        client = self.client()

        async def slow(request: httpx.Request) -> None:
            if str(request.url) == CLAUDE_TOKEN_URL:
                await asyncio.sleep(0.2)

        with client:
            signin_id, state = self.start_claude(client)
            self.claude_ok()
            self.on_request = slow
            bodies: list[dict] = []

            def submit() -> None:
                response = client.post(
                    f"/api/providers/claude/signin/{signin_id}/code",
                    headers=AUTH,
                    json={"code": f"abc#{state}"},
                )
                self.assertEqual(response.status_code, 200, response.text)
                bodies.append(response.json())

            threads = [threading.Thread(target=submit) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual([b["state"] for b in bodies], ["connected", "connected"])
        self.assertEqual(self.calls(CLAUDE_TOKEN_URL), 1)
        self.assertEqual(self.calls(ANTHROPIC_PROFILE_URL), 1)

    def test_replaced_flow_mid_poll_never_saves(self) -> None:
        client = self.client()
        with client:
            signin_id, _ = self.start_codex(client)
            self.clock.advance(seconds=5)
            self.codex_approved()

            async def replace(request: httpx.Request) -> None:
                if str(request.url) == DEVICE_TOKEN_URL:
                    await self.signins.open(FakeFlow(self.clock() + timedelta(minutes=5)))

            self.on_request = replace
            response = self.get(client, "codex", signin_id)
            self.assertEqual(response.status_code, 404)
            self.assertIsNone(self.registry.credential("codex"))
        self.assertEqual(self.calls(CHATGPT_USAGE_URL), 0)

    # --- Ciclo de vida ---

    def test_new_signin_invalidates_old_id(self) -> None:
        client = self.client()
        old, _ = self.start_claude(client)
        new, _ = self.start_claude(client)
        self.assertEqual(self.get(client, "claude", old).status_code, 404)
        self.assertEqual(self.get(client, "claude", new).json()["state"], "pending")

    def test_cancel_then_404(self) -> None:
        client = self.client()
        signin_id, _ = self.start_claude(client)
        url = f"/api/providers/claude/signin/{signin_id}"
        self.assertEqual(client.delete(url, headers=AUTH).status_code, 204)
        got = client.get(url, headers=AUTH)
        self.assertEqual((got.status_code, got.json()["error"]), (404, "signin_not_found"))
        gone = client.delete(url, headers=AUTH)
        self.assertEqual((gone.status_code, gone.json()["error"]), (404, "signin_not_found"))

    def test_unknown_id_and_other_provider_404(self) -> None:
        client = self.client()
        signin_id, _ = self.start_claude(client)
        unknown = self.get(client, "claude", "nope")
        self.assertEqual((unknown.status_code, unknown.json()["error"]), (404, "signin_not_found"))
        other = self.get(client, "codex", signin_id)
        self.assertEqual((other.status_code, other.json()["error"]), (404, "signin_not_found"))
        self.assertEqual(self.get(client, "outro", signin_id).status_code, 404)
        self.assertEqual(client.delete(f"/api/providers/codex/signin/{signin_id}", headers=AUTH).status_code, 404)

    def test_expired_after_ttl(self) -> None:
        client = self.client()
        signin_id, state = self.start_claude(client)
        self.clock.advance(minutes=11)
        expired = self.get(client, "claude", signin_id).json()
        self.assertEqual((expired["state"], expired["error"]), ("expired", "expired"))
        response = client.post(
            f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"abc#{state}"}
        )
        self.assertEqual(response.json()["state"], "expired")
        self.assertEqual(self.requests, [])
        self.clock.advance(minutes=10)
        self.assertEqual(self.get(client, "claude", signin_id).status_code, 404)

    def test_connection_test_failure_keeps_connected(self) -> None:
        client = self.client()
        signin_id, state = self.start_claude(client)
        self.respond(CLAUDE_TOKEN_URL, httpx.Response(200, json={"access_token": CLAUDE_SECRET, "expires_in": 3600}))
        self.respond(ANTHROPIC_PROFILE_URL, httpx.Response(500))
        response = client.post(
            f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"abc#{state}"}
        )
        body = response.json()
        self.assertEqual(body["state"], "connected")
        self.assertEqual(body["provider"]["status"], "test_failed")
        self.assertEqual(self.calls(ANTHROPIC_MODELS_URL), 0)

    def test_responses_never_contain_secrets(self) -> None:
        client = self.client()
        bodies: list[str] = []

        def keep(response: httpx.Response) -> httpx.Response:
            bodies.append(response.text)
            return response

        signin_id, state = self.start_claude(client)
        pasted = "pasted-code-secret"
        self.respond(CLAUDE_TOKEN_URL, httpx.Response(400, json={"error": "invalid_grant"}))
        bodies.append(
            keep(client.post(f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"{pasted}#{state}"})).text
        )
        bodies.append(keep(client.post(f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": 123})).text)
        self.claude_ok()
        bodies.append(
            client.post(f"/api/providers/claude/signin/{signin_id}/code", headers=AUTH, json={"code": f"{pasted}#{state}"}).text
        )
        bodies.append(self.get(client, "claude", signin_id).text)
        bodies.append(client.get("/api/providers", headers=AUTH).text)

        codex_id, started = self.start_codex(client)
        bodies.append(json.dumps(started))
        self.respond(DEVICE_TOKEN_URL, httpx.Response(403, json={}))
        bodies.append(self.get(client, "codex", codex_id).text)
        self.clock.advance(seconds=5)
        self.codex_approved()
        bodies.append(self.get(client, "codex", codex_id).text)
        bodies.append(self.get(client, "codex", codex_id).text)
        bodies.append(client.get("/api/providers", headers=AUTH).text)

        joined = "\n".join(bodies)
        for secret in (state, pasted, CLAUDE_SECRET, DEVICE_ID, AUTH_CODE, VERIFIER, REFRESH, ACCESS, ID_TOKEN):
            self.assertNotIn(secret, joined)
        self.assertIn("connected", joined)


if __name__ == "__main__":
    unittest.main()
