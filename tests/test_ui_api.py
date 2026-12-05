import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from temporalio.service import RPCError, RPCStatusCode

from software_factory.api import create_app
from software_factory.config import Settings
from software_factory.orchestration.metadata import ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.token_usage import WindowSample
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui.http_api import UiBackend
from tests.ui_fixtures import FakeVisibilityClient, record_sessions, session_record

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def rpc_error() -> RPCError:
    return RPCError("fora", RPCStatusCode.UNAVAILABLE, b"")


class UiApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.db = os.path.join(tmp.name, "token_usage.db")
        self.log_dir = os.path.join(tmp.name, "session-logs")
        self.now = NOW
        self.temporal = FakeVisibilityClient()

    def client(self, token: str | None = TOKEN) -> TestClient:
        # O ProvidersBackend cria as tabelas dele ao montar o app; num banco à parte, o da UI
        # continua ausente nos testes de "sem banco".
        providers_db = os.path.join(self.dir, "providers.db")
        settings = Settings(linear_webhook_secret="s", api_token=token, token_usage_db=providers_db)
        backend = UiBackend(
            db_path=self.db,
            log_dir=self.log_dir,
            temporal_ui_url="http://ui:8233",
            webhook_store=WebhookStore(self.db),
            clock=lambda: self.now,
        )
        app = create_app(settings, temporal_client=self.temporal, ui_backend=backend)
        return TestClient(app)

    def get(self, path: str, **params) -> dict:
        response = self.client().get(path, headers=AUTH, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()


class AuthTest(UiApiTestCase):
    def test_sem_token_401(self) -> None:
        response = self.client().get("/api/header")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["www-authenticate"], "Bearer")

    def test_token_errado_401(self) -> None:
        response = self.client().get("/api/header", headers={"Authorization": "Bearer x"})
        self.assertEqual(response.status_code, 401)

    def test_sem_token_configurado_rotas_nao_existem(self) -> None:
        self.assertEqual(self.client(token=None).get("/api/header").status_code, 404)

    def test_webhook_continua_sem_auth(self) -> None:
        # Sem assinatura o próprio webhook recusa; o que não pode aparecer é o desafio do Bearer.
        response = self.client().post("/webhooks/linear", content=b"{}")
        self.assertNotIn("www-authenticate", response.headers)


class HeaderTest(UiApiTestCase):
    def test_header(self) -> None:
        resets = int((NOW + timedelta(hours=2)).timestamp())
        record_sessions(self.db, session_record("s1", windows=(WindowSample(resets, 0.5, 0.85),)))
        self.assertEqual(
            self.get("/api/header"),
            {
                "window": {
                    "utilization": 0.85,
                    "resets_at": (NOW + timedelta(hours=2)).isoformat(),
                    "alert": True,
                }
            },
        )

    def test_header_sem_amostra(self) -> None:
        self.assertEqual(self.get("/api/header"), {"window": None})


class HealthTest(UiApiTestCase):
    def test_health(self) -> None:
        WebhookStore(self.db).touch(NOW - timedelta(hours=1))
        MetadataStore(self.db).upsert_project(
            ProjectSnapshot("p1", "Proj", "PER", None, None), None, (), NOW.isoformat()
        )
        self.assertEqual(
            self.get("/api/health"),
            {
                "temporal": "ok",
                "linear_webhook": {
                    "last_received_at": (NOW - timedelta(hours=1)).isoformat(),
                    "recent": True,
                },
                "workspace": {"projects": 1, "new": False},
            },
        )

    def test_health_webhook_antigo(self) -> None:
        WebhookStore(self.db).touch(NOW - timedelta(hours=25))
        self.assertFalse(self.get("/api/health")["linear_webhook"]["recent"])

    def test_health_so_sessoes_nao_e_novo(self) -> None:
        record_sessions(self.db, session_record("s1"))
        self.assertEqual(self.get("/api/health")["workspace"], {"projects": 0, "new": False})

    def test_health_sem_banco(self) -> None:
        self.assertEqual(
            self.get("/api/health"),
            {
                "temporal": "ok",
                "linear_webhook": {"last_received_at": None, "recent": False},
                "workspace": {"projects": 0, "new": True},
            },
        )
        self.assertFalse(os.path.exists(self.db))

    def test_health_temporal_fora(self) -> None:
        self.temporal = FakeVisibilityClient(error=rpc_error())
        self.assertEqual(self.get("/api/health")["temporal"], "unreachable")


if __name__ == "__main__":
    unittest.main()
