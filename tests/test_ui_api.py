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
from temporalio.client import WorkflowExecutionStatus

from tests.ui_fixtures import (
    FakeVisibilityClient,
    fake_execution,
    issue_snapshot,
    question_event,
    record_sessions,
    seed,
    session_log,
    session_record,
    test_run,
)

RUNNING = WorkflowExecutionStatus.RUNNING
COMPLETED = WorkflowExecutionStatus.COMPLETED


def ago(**delta) -> datetime:
    return NOW - timedelta(**delta)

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


class ExecutionsTest(UiApiTestCase):
    def seed_two(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1", "Primeira", now=ago(days=3).isoformat()),
                issue_snapshot("b", "PER-2", "Segunda", type="bug", now=ago(days=3).isoformat()),
            ],
            sessions=[
                session_record("s1", "a", recorded_at=ago(hours=1).isoformat(), cost_usd=0.5),
                session_record("s2", "b", recorded_at=ago(hours=5).isoformat(), cost_usd=None),
            ],
        )
        self.temporal = FakeVisibilityClient(
            [
                fake_execution("implement-issue-a", "r1", RUNNING, ago(hours=2), stage="implement",
                               activity="implement_issue"),
                fake_execution("review-issue-b", "r2", COMPLETED, ago(hours=6), ago(hours=4),
                               stage="review", outcome="failed"),
            ]
        )

    def test_lista(self) -> None:
        self.seed_two()
        data = self.get("/api/executions")
        self.assertEqual((data["total"], data["page"], data["page_size"]), (2, 1, 25))
        self.assertTrue(data["temporal_available"])
        self.assertFalse(data["truncated"])
        first, second = data["items"]
        self.assertEqual((first["identifier"], first["state"]), ("PER-1", "running"))
        self.assertEqual(first["tokens"]["cost_usd"], 0.5)
        self.assertIsNone(second["tokens"]["cost_usd"])
        self.assertEqual(second["state"], "failed")
        self.assertEqual(first["links"]["temporal"], "http://ui:8233/namespaces/default/workflows/implement-issue-a")
        self.assertEqual(first["status_block"]["activity"], "implement_issue")

    def test_filtro_failed(self) -> None:
        self.seed_two()
        data = self.get("/api/executions", state="failed")
        self.assertEqual([i["identifier"] for i in data["items"]], ["PER-2"])
        data = self.client().get("/api/executions?state=failed&state=running", headers=AUTH).json()
        self.assertEqual(data["total"], 2)

    def test_filtro_tipo(self) -> None:
        self.seed_two()
        self.assertEqual([i["identifier"] for i in self.get("/api/executions", type="BUG")["items"]], ["PER-2"])

    def test_paginacao(self) -> None:
        self.seed_two()
        data = self.get("/api/executions", page=2, page_size=1)
        self.assertEqual([i["identifier"] for i in data["items"]], ["PER-2"])
        self.assertEqual(data["total"], 2)

    def test_periodo(self) -> None:
        seed(self.db, sessions=[session_record("s1", "a", recorded_at=ago(days=10).isoformat())])
        self.assertEqual(self.get("/api/executions")["total"], 0)
        self.assertEqual(self.get("/api/executions", period="14d")["total"], 1)
        self.assertEqual(
            self.get("/api/executions", period="range", **{"from": "2026-11-25", "to": "2026-11-25"})["total"], 1
        )

    def test_temporal_fora(self) -> None:
        self.seed_two()
        self.temporal = FakeVisibilityClient(error=rpc_error())
        data = self.get("/api/executions")
        self.assertFalse(data["temporal_available"])
        self.assertEqual(data["total"], 2)
        self.assertEqual({i["state"] for i in data["items"]}, {None})

    def test_issue_sem_metadado_aparece(self) -> None:
        seed(self.db, sessions=[session_record("s1", "orfa", recorded_at=ago(hours=1).isoformat())])
        (row,) = self.get("/api/executions")["items"]
        self.assertEqual((row["identifier"], row["issue_id"], row["title"]), ("orfa", "orfa", None))

    def test_issue_fora_da_retencao(self) -> None:
        seed(self.db, issues=[issue_snapshot("a", "PER-1", now=ago(hours=1).isoformat())])
        (row,) = self.get("/api/executions")["items"]
        self.assertIsNone(row["state"])
        self.assertTrue(any("'plan-issue-a'" in q for q in self.temporal.queries))

    def test_parametros_invalidos(self) -> None:
        client = self.client()
        for query in ("page=0", "page_size=101", "period=range", "period=range&from=2026-11-01",
                      "state=xyz", "period=mes"):
            with self.subTest(query):
                self.assertEqual(client.get(f"/api/executions?{query}", headers=AUTH).status_code, 422)

    def test_sem_banco(self) -> None:
        data = self.get("/api/executions")
        self.assertEqual((data["items"], data["total"]), ([], 0))
        self.assertFalse(os.path.exists(self.db))


class SearchTest(UiApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        seed(self.db, issues=[issue_snapshot("a", "PER-1", "Login"), issue_snapshot("b", "PER-2", "Outra")])
        self.temporal = FakeVisibilityClient(
            [fake_execution("plan-issue-a", "r1", RUNNING, ago(hours=1), stage="plan")]
        )

    def test_search(self) -> None:
        self.assertEqual(
            self.get("/api/search", q="login"),
            {"items": [{"identifier": "PER-1", "title": "Login", "project": {"id": "p1", "name": "Proj"},
                        "state": "running"}]},
        )
        self.assertIsNone(self.get("/api/search", q="PER-2")["items"][0]["state"])

    def test_search_temporal_fora(self) -> None:
        self.temporal = FakeVisibilityClient(error=rpc_error())
        self.assertIsNone(self.get("/api/search", q="login")["items"][0]["state"])

    def test_search_q_obrigatorio(self) -> None:
        self.assertEqual(self.client().get("/api/search?q=", headers=AUTH).status_code, 422)

    def test_search_sem_banco(self) -> None:
        os.remove(self.db)
        for suffix in ("-wal", "-shm"):
            if os.path.exists(self.db + suffix):
                os.remove(self.db + suffix)
        self.assertEqual(self.get("/api/search", q="x"), {"items": []})


class OverviewTest(UiApiTestCase):
    def seed_week(self) -> None:
        seed(
            self.db,
            merges=[
                ("m1", "PER-1", ago(days=1).isoformat()),
                ("m2", "PER-2", ago(days=6).isoformat()),
                ("m3", "PER-3", ago(days=8).isoformat()),
                ("m4", "PER-4", ago(days=20).isoformat()),
            ],
            sessions=[
                session_record("s1", "a", recorded_at=ago(days=1).isoformat(), cost_usd=1.0),
                session_record("s2", "a", recorded_at=ago(days=2).isoformat(), cost_usd=0.5),
                session_record("s3", "b", recorded_at=ago(days=10).isoformat(), cost_usd=0.5),
            ],
        )

    def test_cards_semana_contra_anterior(self) -> None:
        self.seed_week()
        self.temporal = FakeVisibilityClient(
            [
                fake_execution("implement-issue-a", "r1", RUNNING, ago(days=2), stage="implement"),
                fake_execution("plan-issue-b", "r2", COMPLETED, ago(days=11), ago(days=10), stage="plan"),
            ]
        )
        cards = self.get("/api/overview")["cards"]
        self.assertEqual(cards["merges"], {"current": 2, "previous": 1})
        self.assertEqual(cards["cost"]["current"]["cost_usd"], 1.5)
        self.assertEqual(cards["cost"]["previous"]["cost_usd"], 0.5)
        self.assertEqual(cards["cost"]["current"]["total"], 200)
        self.assertEqual(cards["active_issues"], {"current": 1, "previous": 1})

    def test_needs_you(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", "Primeira")],
            events=[question_event("q1", "a", workflow_id="review-issue-a", reason="sensitive_merge",
                                   files=("x.py",))],
        )
        (entry,) = self.get("/api/overview")["needs_you"]
        self.assertEqual((entry["identifier"], entry["stage"], entry["merge_approval"]), ("PER-1", "review", True))
        self.assertEqual((entry["files"], entry["comment_id"]), (["x.py"], "c-q1"))

    def test_active_inclui_queued_antigo(self) -> None:
        seed(self.db, issues=[issue_snapshot("q", "PER-5", now=ago(days=20).isoformat())])
        self.temporal = FakeVisibilityClient(
            [
                fake_execution("plan-issue-q", "r1", COMPLETED, ago(days=20), ago(days=20), stage="plan",
                               outcome="blocked"),
                fake_execution("plan-issue-z", "r2", COMPLETED, ago(days=1), ago(days=1), stage="plan",
                               outcome="delivered"),
                fake_execution("implement-issue-w", "r3", RUNNING, ago(hours=1), stage="implement",
                               waiting=True, waiting_reason="decision"),
            ]
        )
        data = self.get("/api/overview")
        self.assertEqual([(r["identifier"], r["state"]) for r in data["active"]],
                         [("w", "waiting"), ("PER-5", "queued")])
        self.assertIn("FactoryOutcome = 'blocked'", self.temporal.queries[0])
        self.assertIn("links", data["active"][0])

    def test_temporal_fora(self) -> None:
        self.seed_week()
        self.temporal = FakeVisibilityClient(error=rpc_error())
        data = self.get("/api/overview")
        self.assertFalse(data["temporal_available"])
        self.assertEqual(data["cards"]["merges"], {"current": 2, "previous": 1})
        self.assertEqual(data["cards"]["cost"]["current"]["cost_usd"], 1.5)
        self.assertEqual(data["cards"]["active_issues"], {"current": None, "previous": None})
        self.assertEqual(data["active"], [])

    def test_sem_banco(self) -> None:
        data = self.get("/api/overview")
        self.assertEqual(data["needs_you"], [])
        self.assertEqual(data["active"], [])
        self.assertEqual(data["cards"]["merges"], {"current": 0, "previous": 0})
        self.assertEqual(data["cards"]["active_issues"], {"current": 0, "previous": 0})
        self.assertIsNone(data["cards"]["cost"]["current"]["cost_usd"])
        self.assertEqual(data["cards"]["cost"]["current"]["total"], 0)
        self.assertFalse(os.path.exists(self.db))


class DetailTest(UiApiTestCase):
    def seed_detail(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", "Primeira", epic=("PER-24", "Épica"),
                                   now=ago(days=1).isoformat())],
            sessions=[session_record("s1", "a", run_id="r1", recorded_at=ago(hours=1).isoformat())],
            logs=[session_log("s1", "a", run_id="r1", started_at=ago(hours=1, minutes=30).isoformat(),
                              finished_at=ago(hours=1).isoformat())],
            tests=[test_run("t1", "a", run_id="r1", started_at=ago(minutes=50).isoformat(),
                            finished_at=ago(minutes=45).isoformat())],
        )
        self.temporal = FakeVisibilityClient(
            [fake_execution("implement-issue-a", "r1", RUNNING, ago(hours=2), stage="implement", attempt=1)]
        )

    def test_detalhe_por_identifier(self) -> None:
        self.seed_detail()
        data = self.get("/api/executions/per-1")
        header = data["header"]
        self.assertEqual((header["identifier"], header["state"]), ("PER-1", "running"))
        self.assertEqual(header["epic"], {"identifier": "PER-24", "title": "Épica"})
        self.assertEqual(header["started_at"], ago(days=1).isoformat())
        self.assertEqual(header["running_for_s"], 7200.0)
        self.assertIn("links", header)
        self.assertTrue(data["temporal_available"])
        (stage,) = data["runs"]
        (run,) = stage["runs"]
        self.assertEqual((run["attempt"], run["status"]), (1, "running"))
        self.assertEqual([s["key"] for s in run["sessions"]], ["s1", "t1"])
        self.assertEqual(data["cards"]["tokens"]["total"], 100)

    def test_detalhe_por_issue_id_sem_metadado(self) -> None:
        seed(self.db, sessions=[session_record("s1", "orfa")])
        data = self.get("/api/executions/orfa")
        self.assertEqual((data["header"]["identifier"], data["header"]["title"]), ("orfa", None))
        self.assertIsNone(data["header"]["epic"])
        self.assertEqual(data["header"]["started_at"], None)

    def test_404(self) -> None:
        seed(self.db, sessions=[session_record("s1", "a")])
        self.assertEqual(self.client().get("/api/executions/nada", headers=AUTH).status_code, 404)

    def test_temporal_fora(self) -> None:
        self.seed_detail()
        self.temporal = FakeVisibilityClient(error=rpc_error())
        data = self.get("/api/executions/PER-1")
        self.assertFalse(data["temporal_available"])
        self.assertIsNone(data["header"]["state"])
        (run,) = data["runs"][0]["runs"]
        self.assertEqual((run["status"], run["run_id"]), (None, "r1"))

    def test_sem_banco_404(self) -> None:
        self.assertEqual(self.client().get("/api/executions/PER-1", headers=AUTH).status_code, 404)
        self.assertFalse(os.path.exists(self.db))


if __name__ == "__main__":
    unittest.main()
