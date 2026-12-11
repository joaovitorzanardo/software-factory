import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from software_factory.api import create_private_app
from software_factory.config import Settings
from software_factory.orchestration.token_store import TokenStore
from software_factory.providers.base import LimitReason
from software_factory.providers.config_store import ProviderStore
from software_factory.providers.credentials import CredentialKind, EnvCredentials
from software_factory.providers.http_api import ProvidersBackend
from software_factory.providers.limit_store import ProviderLimit, ProviderLimitStore
from software_factory.providers.registry import ProviderRegistry
from software_factory.providers.secrets import SecretBox
from software_factory.providers.test_store import ProviderTestStore
from tests.test_webhook import FakeTemporalClient

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SECRET = "sk-ant-api03-secretsecretsecret1234"


class ProvidersApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "token_usage.db")
        self.key = Fernet.generate_key().decode()
        self.responses: list[httpx.Response] = []
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def client(self, env: EnvCredentials | None = None, key: str | None = "default") -> TestClient:
        key = self.key if key == "default" else key
        store = ProviderStore(self.path, SecretBox(key) if key else None)
        registry = ProviderRegistry(env or EnvCredentials(), store, "/repo", "gpt-x")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        backend = ProvidersBackend(
            registry, ProviderTestStore(self.path), TokenStore(self.path), ProviderLimitStore(self.path), self.http
        )
        settings = Settings(linear_webhook_secret="s", api_token=TOKEN)
        app = create_private_app(settings, temporal_client=FakeTemporalClient(), providers_backend=backend)
        return TestClient(app)

    def set_secret(self, client: TestClient, provider: str = "claude", value: str = SECRET):
        return client.put(f"/api/providers/{provider}/credential", headers=AUTH, json={"kind": "api_key", "value": value})

    def providers(self, client: TestClient) -> dict[str, dict]:
        response = client.get("/api/providers", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        return {p["id"]: p for p in response.json()["providers"]}

    def test_put_por_cookie_exige_x_factory_ui(self) -> None:
        client = self.client()
        self.assertEqual(client.post("/api/session", json={"token": TOKEN}).status_code, 204)
        self.assertEqual(client.get("/api/providers").status_code, 200)
        url = "/api/providers/claude/credential"
        body = {"kind": "api_key", "value": SECRET}
        self.assertEqual(client.put(url, json=body).status_code, 403)
        self.assertEqual(client.put(url, json=body, headers={"X-Factory-UI": "1"}).status_code, 200)

    def test_missing_token_401(self) -> None:
        response = self.client().get("/api/providers")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["www-authenticate"], "Bearer")

    def test_wrong_token_401(self) -> None:
        client = self.client()
        self.assertEqual(client.get("/api/providers", headers={"Authorization": "Bearer " + "x" * 32}).status_code, 401)
        self.assertEqual(client.get("/api/providers", headers={"Authorization": TOKEN}).status_code, 401)

    def test_list_shows_default_config_and_both_providers(self) -> None:
        response = self.client().get("/api/providers", headers=AUTH)
        body = response.json()
        self.assertEqual(body["config"], {"primary": "claude", "fallback": None, "failover": False})
        self.assertEqual([p["id"] for p in body["providers"]], ["claude", "codex"])
        claude, codex = body["providers"]
        self.assertEqual((claude["role"], codex["role"]), ("primary", None))
        self.assertEqual((claude["status"], codex["status"]), ("disconnected", "disconnected"))
        self.assertEqual(claude["label"], "Claude Code")

    def test_list_shows_expires_at(self) -> None:
        client = self.client()
        when = datetime.now(UTC) + timedelta(days=30)
        ProviderStore(self.path, SecretBox(self.key)).set_credential("claude", CredentialKind.ACCOUNT, "tok", when)
        self.assertEqual(self.providers(client)["claude"]["expires_at"], when.isoformat())
        self.assertEqual(self.set_secret(client).status_code, 200)
        self.assertIsNone(self.providers(client)["claude"]["expires_at"])

    def test_save_and_read_config(self) -> None:
        client = self.client()
        config = {"primary": "codex", "fallback": "claude", "failover": True}
        response = client.put("/api/providers/config", headers=AUTH, json=config)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["config"], config)
        self.assertEqual(client.get("/api/providers", headers=AUTH).json()["config"], config)
        self.assertEqual(self.providers(client)["claude"]["role"], "fallback")

    def test_invalid_config_422(self) -> None:
        client = self.client()
        response = client.put("/api/providers/config", headers=AUTH, json={"primary": "claude", "failover": True})
        self.assertEqual(response.status_code, 422)
        self.assertIn("failover exige", response.text)
        self.assertEqual(client.put("/api/providers/config", headers=AUTH, json={"primary": "x"}).status_code, 422)

    def test_set_credential_then_list_masks(self) -> None:
        client = self.client()
        response = self.set_secret(client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "connected")
        claude = self.providers(client)["claude"]
        self.assertEqual((claude["status"], claude["mask"], claude["credential_source"]), ("connected", "••••1234", "store"))
        self.assertEqual(claude["auth_method"], "api_key")
        self.assertFalse(claude["managed_by_env"])

    def test_invalid_credential_body_422_without_echo(self) -> None:
        client = self.client()
        for body in ({"kind": "nope", "value": SECRET}, {"value": SECRET}, SECRET, {"kind": "api_key", "value": ""}):
            response = client.put("/api/providers/claude/credential", headers=AUTH, json=body)
            self.assertEqual(response.status_code, 422, body)
            self.assertNotIn(SECRET, response.text)

    def test_set_credential_without_master_key_503(self) -> None:
        response = self.set_secret(self.client(key=None))
        self.assertEqual(response.status_code, 503)

    def test_set_env_credential_409(self) -> None:
        client = self.client(env=EnvCredentials(anthropic_api_key="sk-ant-env-0000000000000"))
        response = self.set_secret(client)
        self.assertEqual(response.status_code, 409)
        self.assertIn("ANTHROPIC_API_KEY", response.json()["detail"])
        claude = self.providers(client)["claude"]
        self.assertTrue(claude["managed_by_env"])
        self.assertEqual(claude["credential_source"], "env")

    def test_delete_env_credential_409(self) -> None:
        client = self.client(env=EnvCredentials(anthropic_api_key="sk-ant-env-0000000000000"))
        self.assertEqual(client.delete("/api/providers/claude/credential", headers=AUTH).status_code, 409)

    def test_delete_credential_204(self) -> None:
        client = self.client()
        self.set_secret(client)
        self.assertEqual(client.delete("/api/providers/claude/credential", headers=AUTH).status_code, 204)
        self.assertEqual(self.providers(client)["claude"]["status"], "disconnected")
        self.assertEqual(client.delete("/api/providers/claude/credential", headers=AUTH).status_code, 204)

    def test_unknown_provider_404(self) -> None:
        client = self.client()
        self.assertEqual(self.set_secret(client, provider="gemini").status_code, 404)
        self.assertEqual(client.delete("/api/providers/gemini/credential", headers=AUTH).status_code, 404)
        self.assertEqual(client.post("/api/providers/gemini/test", headers=AUTH).status_code, 404)

    def test_test_records_result_and_401_marks_expired(self) -> None:
        client = self.client()
        self.set_secret(client)
        self.responses.append(httpx.Response(401, json={"error": {"message": "invalid x-api-key"}}))
        response = client.post("/api/providers/claude/test", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["ok"], body["auth_error"], body["message"]), (False, True, "HTTP 401: invalid x-api-key"))
        self.assertTrue(body["tested_at"].endswith("+00:00"))
        claude = self.providers(client)["claude"]
        self.assertEqual(claude["status"], "expired")
        self.assertEqual(claude["last_test"]["message"], "HTTP 401: invalid x-api-key")
        self.assertEqual(self.requests[0].headers["x-api-key"], SECRET)

    def test_new_credential_drops_old_failed_test(self) -> None:
        client = self.client()
        self.set_secret(client)
        self.responses.append(httpx.Response(401, json={}))
        client.post("/api/providers/claude/test", headers=AUTH)
        self.set_secret(client, value=SECRET + "new")
        claude = self.providers(client)["claude"]
        self.assertEqual(claude["status"], "connected")
        self.assertIsNone(claude["last_test"])

    def test_network_error_is_test_failed_200(self) -> None:
        client = self.client()
        self.set_secret(client)

        def fail(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down", request=request)

        self.http._transport = httpx.MockTransport(fail)
        response = client.post("/api/providers/claude/test", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message"], "falha de rede: ConnectError")
        self.assertEqual(self.providers(client)["claude"]["status"], "test_failed")

    def test_test_without_credential_409(self) -> None:
        response = self.client().post("/api/providers/claude/test", headers=AUTH)
        self.assertEqual(response.status_code, 409)
        self.assertIn("configure a credencial antes de testar", response.text)

    def test_response_never_contains_secret(self) -> None:
        client = self.client()
        texts = [self.set_secret(client).text, client.get("/api/providers", headers=AUTH).text]
        self.responses.append(httpx.Response(401, json={"error": {"message": f"bad key {SECRET}"}}))
        texts.append(client.post("/api/providers/claude/test", headers=AUTH).text)
        texts.append(client.get("/api/providers", headers=AUTH).text)
        for text in texts:
            self.assertNotIn(SECRET, text)

    def test_undecryptable_credential_lists_as_disconnected(self) -> None:
        self.set_secret(self.client())
        client = self.client(key=Fernet.generate_key().decode())
        claude = self.providers(client)["claude"]
        self.assertEqual(claude["status"], "disconnected")
        self.assertIn("FACTORY_CREDENTIALS_KEY", claude["error"])
        self.assertEqual(client.post("/api/providers/claude/test", headers=AUTH).status_code, 409)

    def test_credential_without_master_key_lists_as_disconnected(self) -> None:
        self.set_secret(self.client())
        claude = self.providers(self.client(key=None))["claude"]
        self.assertEqual(claude["status"], "disconnected")
        self.assertIn("FACTORY_CREDENTIALS_KEY", claude["error"])

    def test_window_and_limit_in_list(self) -> None:
        client = self.client()
        resets = int((datetime.now(UTC) + timedelta(hours=2)).timestamp())
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                "INSERT INTO session_windows(session_key, resets_at, util_first, util_last, provider)"
                " VALUES ('k', ?, 0.1, 0.42, 'claude')",
                (resets,),
            )
        ProviderLimitStore(self.path).record(
            ProviderLimit("codex", LimitReason.API_CREDIT, None, datetime.now(UTC))
        )
        providers = self.providers(client)
        window = providers["claude"]["window"]
        self.assertEqual(window["utilization"], 0.42)
        self.assertEqual(datetime.fromisoformat(window["resets_at"]).timestamp(), resets)
        self.assertEqual(providers["codex"]["limit"], {"reason": "api_credit", "resets_at": None})
        self.assertIsNone(providers["claude"]["limit"])
        self.assertIsNone(providers["codex"]["window"])

    def test_test_and_last_test_carry_error_code(self) -> None:
        client = self.client()
        self.set_secret(client)
        self.responses.append(httpx.Response(401, json={"error": {"message": "invalid x-api-key"}}))
        body = client.post("/api/providers/claude/test", headers=AUTH).json()
        self.assertEqual((body["error_code"], body["http_status"]), ("rejected", 401))
        last = self.providers(client)["claude"]["last_test"]
        self.assertEqual((last["error_code"], last["http_status"]), ("rejected", 401))

    def test_view_has_new_fields_and_env_var_never_leaks_value(self) -> None:
        client = self.client(env=EnvCredentials(anthropic_api_key=SECRET))
        claude = self.providers(client)["claude"]
        self.assertEqual(claude["env_var"], "ANTHROPIC_API_KEY")
        for key in ("status_reason", "expired_at", "renewal", "account_display", "plan_label"):
            self.assertIn(key, claude)
        self.assertIsNone(self.providers(client)["codex"]["env_var"])
        self.assertNotIn(SECRET, client.get("/api/providers", headers=AUTH).text)

    def test_listing_tasks_connector_and_disconnect_impact(self) -> None:
        client = self.client()
        client.put("/api/providers/config", headers=AUTH, json={"primary": "claude", "fallback": "codex", "failover": True})
        body = client.get("/api/providers", headers=AUTH).json()
        self.assertEqual(body["tasks"]["state"], "stopped")  # nada conectado
        self.assertEqual(body["connector"]["title"], "Automatic failover is unavailable.")
        self.assertIsNone(self.providers(client)["claude"]["disconnect_impact"])
        self.set_secret(client)
        self.set_secret(client, "codex", "sk-proj-codexcodexcodex1234")
        body = client.get("/api/providers", headers=AUTH).json()
        self.assertEqual((body["tasks"]["state"], body["tasks"]["active_provider"]), ("primary", "claude"))
        self.assertEqual(
            body["connector"],
            {
                "title": "If Claude Code hits its usage limit → switch to Codex",
                "detail": "Switches to the fallback provider at the next session. Work done so far is kept.",
                "can_toggle": True,
            },
        )
        self.assertEqual(self.providers(client)["claude"]["disconnect_impact"]["code"], "stops_tasks")
        saved = client.put("/api/providers/config", headers=AUTH, json={"primary": "claude", "fallback": None}).json()
        self.assertEqual(saved["connector"]["title"], "No fallback provider")
        self.assertEqual(saved["tasks"]["state"], "primary")

    def test_failover_on_without_codex_can_still_be_turned_off(self) -> None:
        # Desligar o failover nunca é bloqueado; só ligar exige o outro provedor.
        client = self.client()
        client.put("/api/providers/config", headers=AUTH, json={"primary": "claude", "fallback": "codex", "failover": True})
        self.set_secret(client)
        connector = client.get("/api/providers", headers=AUTH).json()["connector"]
        self.assertEqual((connector["title"], connector["can_toggle"]), ("Automatic failover is unavailable.", True))

    def test_failover_summary_when_primary_limited(self) -> None:
        client = self.client()
        client.put("/api/providers/config", headers=AUTH, json={"primary": "claude", "fallback": "codex", "failover": True})
        self.set_secret(client)
        self.set_secret(client, "codex", "sk-proj-codexcodexcodex1234")
        resets = int((datetime.now(UTC) + timedelta(hours=2)).timestamp())
        ProviderLimitStore(self.path).record(ProviderLimit("claude", LimitReason.FIVE_HOUR, resets, datetime.now(UTC)))
        tasks = client.get("/api/providers", headers=AUTH).json()["tasks"]
        self.assertEqual((tasks["state"], tasks["active_provider"], tasks["failover_from"]), ("failover", "codex", "claude"))
        self.assertEqual(tasks["text"], "Claude Code hit its usage limit, so tasks run on Codex.")
        ProviderLimitStore(self.path).record(ProviderLimit("codex", LimitReason.FIVE_HOUR, resets + 60, datetime.now(UTC)))
        tasks = client.get("/api/providers", headers=AUTH).json()["tasks"]
        self.assertEqual(tasks["state"], "paused")
        self.assertEqual(datetime.fromisoformat(tasks["resumes_at"]).timestamp(), resets)

    def test_env_managed_has_no_disconnect_impact(self) -> None:
        client = self.client(env=EnvCredentials(anthropic_api_key=SECRET))
        self.assertIsNone(self.providers(client)["claude"]["disconnect_impact"])

    def test_errors_carry_stable_code_next_to_detail(self) -> None:
        client = self.client(env=EnvCredentials(anthropic_api_key=SECRET))
        r = client.post("/api/providers/nope/test", headers=AUTH)
        self.assertEqual((r.status_code, r.json()["error"]), (404, "unknown_provider"))
        self.assertEqual(r.json()["detail"], "provedor desconhecido: nope")
        r = client.delete("/api/providers/claude/credential", headers=AUTH)
        self.assertEqual((r.status_code, r.json()["error"]), (409, "env_managed"))
        r = client.put("/api/providers/claude/credential", headers=AUTH, json={"kind": "api_key", "value": "x"})
        self.assertEqual((r.status_code, r.json()["error"]), (409, "env_managed"))
        r = client.put("/api/providers/config", headers=AUTH, json={"primary": 1})
        self.assertEqual((r.status_code, r.json()["error"]), (422, "invalid_body"))
        r = client.post("/api/providers/codex/test", headers=AUTH)
        self.assertEqual((r.status_code, r.json()["error"]), (409, "no_credential"))

    def test_master_key_missing_codes(self) -> None:
        client = self.client(key=None)
        r = self.set_secret(client)
        self.assertEqual((r.status_code, r.json()["error"]), (503, "master_key_missing"))

    def test_test_with_unreadable_credential_codes(self) -> None:
        self.set_secret(self.client())
        r = self.client(key=None).post("/api/providers/claude/test", headers=AUTH)
        self.assertEqual((r.status_code, r.json()["error"]), (409, "master_key_missing"))
        r = self.client(key=Fernet.generate_key().decode()).post("/api/providers/claude/test", headers=AUTH)
        self.assertEqual((r.status_code, r.json()["error"]), (409, "undecryptable"))

    def test_auth_401_keeps_plain_shape(self) -> None:
        r = self.client().get("/api/providers")
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("error", r.json())


if __name__ == "__main__":
    unittest.main()
