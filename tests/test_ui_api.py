import dataclasses
import gzip
import hashlib
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from fastapi.testclient import TestClient
from temporalio.service import RPCError, RPCStatusCode

from software_factory.api import create_private_app
from software_factory.config import Settings
from software_factory.orchestration.metadata import ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.models import PullRecord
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
FAILED = WorkflowExecutionStatus.FAILED
TIMED_OUT = WorkflowExecutionStatus.TIMED_OUT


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

    def client(self) -> TestClient:
        # O ProvidersBackend cria as tabelas dele ao montar o app; num banco à parte, o da UI
        # continua ausente nos testes de "sem banco".
        providers_db = os.path.join(self.dir, "providers.db")
        settings = Settings(linear_webhook_secret="s", api_token=TOKEN, token_usage_db=providers_db)
        backend = UiBackend(
            db_path=self.db,
            log_dir=self.log_dir,
            temporal_ui_url="http://ui:8233",
            webhook_store=WebhookStore(self.db),
            clock=lambda: self.now,
        )
        app = create_private_app(settings, temporal_client=self.temporal, ui_backend=backend)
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
                },
                "needs_you_count": 0,
                "linear_url": None,
            },
        )

    def test_header_sem_amostra(self) -> None:
        self.assertEqual(
            self.get("/api/header"), {"window": None, "needs_you_count": 0, "linear_url": None}
        )

    def test_header_needs_you_e_linear(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot()],
            events=[question_event("q1"), question_event("q2")],
        )
        body = self.get("/api/header")
        self.assertEqual(body["needs_you_count"], 2)
        self.assertEqual(body["linear_url"], "https://linear.app/x")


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

    def test_options_types(self) -> None:
        self.seed_two()
        self.assertEqual(self.get("/api/executions")["options"], {"types": ["bug", "feature"]})
        filtered = self.get("/api/executions", state="running")
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["options"], {"types": ["bug", "feature"]})

    def test_sort_cost(self) -> None:
        self.seed_two()
        record_sessions(self.db, session_record("s3", "b", recorded_at=ago(hours=5).isoformat(), cost_usd=2.0))
        ids = lambda data: [i["identifier"] for i in data["items"]]
        self.assertEqual(ids(self.get("/api/executions")), ["PER-1", "PER-2"])
        self.assertEqual(ids(self.get("/api/executions", sort="cost")), ["PER-2", "PER-1"])

    def test_sort_invalido_422(self) -> None:
        self.assertEqual(self.client().get("/api/executions?sort=x", headers=AUTH).status_code, 422)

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

    def test_lista_com_sha_e_textos(self) -> None:
        pull = PullRecord("b", "https://github.com/o/r/pull/142", "merged", "abc", "squash")
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1", now=ago(days=1).isoformat()),
                issue_snapshot("b", "PER-2", repo="o/r", pull=pull, now=ago(days=1).isoformat()),
            ],
            events=[question_event("q1", "a", workflow_id="review-issue-a", reason="sensitive_merge",
                                   files=("CLAUDE.md",), sha="a1b2c3d4e5f6")],
        )
        self.temporal = FakeVisibilityClient(
            [
                fake_execution("review-issue-a", "r1", RUNNING, ago(hours=1), stage="review",
                               waiting=True, waiting_reason="sensitive_merge"),
                fake_execution("review-issue-b", "r2", COMPLETED, ago(hours=6), ago(hours=4),
                               stage="review", outcome="merged"),
            ]
        )
        items = {i["identifier"]: i for i in self.get("/api/executions")["items"]}
        self.assertEqual(items["PER-1"]["question"]["sha"], "a1b2c3d4e5f6")
        self.assertIs(items["PER-1"]["question"]["answerable"], True)
        self.assertEqual(items["PER-2"]["status_block"]["outcome_text"], "Squash merged into main · PR #142.")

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

    def seed_merge_question(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", "Primeira")],
            events=[question_event("q1", "a", workflow_id="review-issue-a", reason="sensitive_merge",
                                   files=("CLAUDE.md",), sha="a1b2c3d4e5f6",
                                   expires_at=ago(hours=-5).isoformat())],
        )

    def test_needs_you_sha_e_answerable(self) -> None:
        self.seed_merge_question()
        self.temporal = FakeVisibilityClient(
            [fake_execution("review-issue-a", "r1", RUNNING, ago(hours=1), stage="review", waiting=True,
                            waiting_reason="sensitive_merge")]
        )
        (entry,) = self.get("/api/overview")["needs_you"]
        self.assertEqual((entry["sha"], entry["sha_short"]), ("a1b2c3d4e5f6", "a1b2c3d"))
        self.assertEqual(entry["reason_text"], "Approve merge: changes CLAUDE.md")
        self.assertIs(entry["expires_soon"], True)
        self.assertIs(entry["answerable"], True)

    def test_needs_you_pergunta_orfa(self) -> None:
        # Review Focus 1: o evento é do run r1, que fechou; quem roda agora é o r2.
        self.seed_merge_question()
        self.temporal = FakeVisibilityClient(
            [
                fake_execution("review-issue-a", "r1", COMPLETED, ago(hours=3), ago(hours=2), stage="review",
                               outcome="stopped"),
                fake_execution("review-issue-a", "r2", RUNNING, ago(hours=1), stage="review"),
            ]
        )
        (entry,) = self.get("/api/overview")["needs_you"]
        self.assertIs(entry["answerable"], False)
        self.temporal = FakeVisibilityClient(error=rpc_error())
        (entry,) = self.get("/api/overview")["needs_you"]
        self.assertIs(entry["answerable"], False)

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
        (attempt,) = stage["attempts"]
        self.assertEqual((stage["stage"], stage["duration_s"]), ("implement", 7200.0))
        self.assertEqual(attempt["round"], 0)
        test_node = next(s for s in attempt["sessions"] if s["key"] == "t1")
        self.assertEqual(test_node["command"], "make test")
        self.assertEqual([s["key"] for s in attempt["sessions"]], ["s1", "t1"])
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
        (attempt,) = data["runs"][0]["attempts"]
        self.assertEqual([s["key"] for s in attempt["sessions"]], ["s1", "t1"])

    def test_bloco_de_estado_textos(self) -> None:
        with self.subTest("queued"):
            seed(self.db, issues=[issue_snapshot("a", "PER-1", blocked_by=("ATL-131",))])
            self.temporal = FakeVisibilityClient(
                [fake_execution("plan-issue-a", "r1", COMPLETED, ago(days=1), ago(days=1), stage="plan",
                                outcome="blocked")]
            )
            block = self.get("/api/executions/PER-1")["header"]["status_block"]
            self.assertEqual(block["blocked_by"], ["ATL-131"])
            self.assertEqual(block["outcome_text"], "Waiting for ATL-131 to be done.")
        with self.subTest("merged"):
            pull = PullRecord("b", "https://github.com/o/r/pull/142", "merged", "abc", "squash")
            seed(self.db, issues=[issue_snapshot("b", "PER-2", repo="o/r", pull=pull)])
            self.temporal = FakeVisibilityClient(
                [fake_execution("review-issue-b", "r1", COMPLETED, ago(hours=3), ago(hours=2),
                                stage="review", outcome="merged")]
            )
            block = self.get("/api/executions/PER-2")["header"]["status_block"]
            self.assertEqual(block["outcome_text"], "Squash merged into main · PR #142.")
        with self.subTest("running com provedor"):
            seed(
                self.db,
                issues=[issue_snapshot("c", "PER-3")],
                logs=[session_log("s1", "c", provider="codex", finished_at=None,
                                  started_at=ago(minutes=30).isoformat())],
            )
            self.temporal = FakeVisibilityClient(
                [fake_execution("implement-issue-c", "r1", RUNNING, ago(hours=1), stage="implement",
                                activity="implement_plan")]
            )
            header = self.get("/api/executions/PER-3")["header"]
            self.assertEqual(
                header["status_block"]["activity_text"], "Codex is implementing the plan (implement_plan)."
            )
            self.assertEqual(header["steps"][1]["started_at"], ago(hours=1).isoformat())
            self.assertIsNone(header["steps"][1]["finished_at"])

    def test_sem_banco_404(self) -> None:
        self.assertEqual(self.client().get("/api/executions/PER-1", headers=AUTH).status_code, 404)
        self.assertFalse(os.path.exists(self.db))


class RetryHintApiTest(UiApiTestCase):
    def seed_failed(self, execution) -> None:
        seed(self.db,
             issues=[issue_snapshot("a", "PER-1", "Primeira", now=ago(hours=1).isoformat())],
             sessions=[session_record("s1", "a", recorded_at=ago(hours=1).isoformat())])
        self.temporal = FakeVisibilityClient([execution])

    def test_detalhe_e_lista_trazem_retry_hint(self) -> None:
        self.seed_failed(fake_execution("implement-issue-a", "r1", FAILED, ago(hours=3), ago(hours=2),
                                        stage="implement", outcome="failed"))
        text = "Move the issue back to In Progress to retry."
        self.assertEqual(self.get("/api/executions/PER-1")["header"]["status_block"]["retry_hint"], text)
        (row,) = self.get("/api/executions")["items"]
        self.assertEqual(row["status_block"]["retry_hint"], text)

    def test_detalhe_etapa_desconhecida(self) -> None:
        self.seed_failed(fake_execution("plan-issue-a", "r1", TIMED_OUT, ago(hours=3), ago(hours=2)))
        header = self.get("/api/executions/PER-1")["header"]
        self.assertEqual(header["state"], "failed")
        self.assertEqual(header["status_block"]["retry_hint"], "Check the run in Temporal before retrying.")

    def test_temporal_fora_sem_retry_hint(self) -> None:
        self.seed_failed(fake_execution("implement-issue-a", "r1", FAILED, ago(hours=3), ago(hours=2),
                                        stage="implement", outcome="failed"))
        self.temporal = FakeVisibilityClient(error=rpc_error())
        self.assertIsNone(self.get("/api/executions/PER-1")["header"]["status_block"])


def log_line(i: int) -> str:
    return json.dumps({"ts": f"t{i}", "level": "INFO", "text": f"linha {i}"}) + "\n"


class SessionTest(UiApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        os.makedirs(os.path.join(self.log_dir, "2026-12-05"))
        self.log_path = os.path.join(self.log_dir, "2026-12-05", "sessao-1.jsonl")

    def write_log(self, count: int, mtime: datetime | None = None) -> None:
        with open(self.log_path, "w") as fh:
            fh.write("".join(log_line(i) for i in range(count)))
        if mtime:
            os.utime(self.log_path, (mtime.timestamp(), mtime.timestamp()))

    def seed_session(self, status_running: bool = False, log_path: str | None = "default") -> None:
        path = self.log_path if log_path == "default" else log_path
        finished = None if status_running else ago(minutes=5).isoformat()
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", "Primeira")],
            sessions=[] if status_running else [session_record("sessao-1abcdef", "a", cost_usd=0.4)],
            logs=[session_log("sessao-1abcdef", "a", started_at=ago(minutes=20).isoformat(),
                              finished_at=finished, log_path=path, raw_path="/segredo/raw.jsonl",
                              activity="implement_issue")],
        )

    def test_cabecalho_auth_kind(self) -> None:
        seed(self.db, issues=[issue_snapshot("a", "PER-1", "Primeira")],
             sessions=[dataclasses.replace(session_record("s-key", "a"), auth_kind="subscription")])
        self.assertEqual(self.get("/api/sessions/s-key")["auth_kind"], "subscription")

    def test_cabecalho(self) -> None:
        self.seed_session()
        self.write_log(1)
        data = self.get("/api/sessions/sessao-1abcdef")
        self.assertEqual(data["issue"], {"identifier": "PER-1", "title": "Primeira"})
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["duration_s"], 900.0)
        self.assertEqual(data["tokens"]["cost_usd"], 0.4)
        self.assertNotIn("log_path", data)
        self.assertNotIn("raw_path", data)
        self.assertNotIn("segredo", json.dumps(data))

    def test_cabecalho_failover_e_janela(self) -> None:
        resets = int((NOW + timedelta(hours=2)).timestamp())
        seed(self.db, issues=[issue_snapshot("a", "PER-1", "Primeira")],
             sessions=[session_record("s-win", "a", failover_from="codex",
                                      windows=(WindowSample(resets, 0.10, 0.15),))])
        data = self.get("/api/sessions/s-win")
        self.assertEqual(data["failover_from"], "codex")
        self.assertEqual(data["window"]["provider"], "claude")
        self.assertAlmostEqual(data["window"]["share"], 0.05)
        self.assertEqual(data["window"]["resets_at"], (NOW + timedelta(hours=2)).isoformat())
        self.assertEqual(data["window_text"], "Used 5.0% of Claude's 5-hour window")
        for hidden in ("windows", "window_provider", "log_path"):
            self.assertNotIn(hidden, data)

    def test_cabecalho_sem_amostras_de_janela(self) -> None:
        seed(self.db, issues=[issue_snapshot("a", "PER-1", "Primeira")],
             sessions=[dataclasses.replace(session_record("s-api", "a"), auth_kind="api_key")])
        data = self.get("/api/sessions/s-api")
        self.assertIsNone(data["window"])
        self.assertIsNone(data["window_text"])
        self.assertNotIn("windows", data)

    def test_cabecalho_teste(self) -> None:
        seed(self.db, tests=[test_run("t1", "a")])
        data = self.get("/api/sessions/t1")
        self.assertEqual((data["kind"], data["command"], data["exit_code"]), ("run_tests", "make test", 1))
        self.assertIsNone(data["tokens"])
        self.assertEqual(data["issue"], {"identifier": "a", "title": None})

    def test_stale(self) -> None:
        self.seed_session(status_running=True)
        self.write_log(1, mtime=NOW - timedelta(minutes=11))
        self.assertEqual(self.get("/api/sessions/sessao-1abcdef")["status"], "stale")
        from software_factory.ui.reads import readonly, session_header

        with readonly(self.db) as conn:
            self.assertEqual(session_header(conn, "sessao-1abcdef")["status"], "running")

    def test_rodando_recente_nao_e_stale(self) -> None:
        self.seed_session(status_running=True)
        self.write_log(1, mtime=NOW - timedelta(minutes=2))
        self.assertEqual(self.get("/api/sessions/sessao-1abcdef")["status"], "running")

    def test_rodando_sem_arquivo_e_stale(self) -> None:
        self.seed_session(status_running=True)
        self.assertEqual(self.get("/api/sessions/sessao-1abcdef")["status"], "stale")

    def test_log_cursor(self) -> None:
        self.seed_session(status_running=True)
        self.write_log(3, mtime=NOW)
        with mock.patch("software_factory.ui.http_api.LOG_PAGE_LINES", 2):
            first = self.get("/api/sessions/sessao-1abcdef/log")
            second = self.get("/api/sessions/sessao-1abcdef/log", cursor=first["next_cursor"])
        self.assertEqual([l["text"] for l in first["lines"]], ["linha 0", "linha 1"])
        self.assertFalse(first["done"])
        self.assertEqual([l["text"] for l in second["lines"]], ["linha 2"])
        self.assertEqual(second["lines"][0], {"ts": "t2", "level": "INFO", "text": "linha 2"})

    def test_log_de_sessao_morta_termina(self) -> None:
        self.seed_session(status_running=True)
        self.write_log(2, mtime=NOW - timedelta(minutes=11))
        first = self.get("/api/sessions/sessao-1abcdef/log")
        self.assertEqual(len(first["lines"]), 2)
        self.assertTrue(first["done"])

    def test_log_concluido_sem_gz_termina(self) -> None:
        self.seed_session()
        self.write_log(3)
        with mock.patch("software_factory.ui.http_api.LOG_PAGE_LINES", 2):
            first = self.get("/api/sessions/sessao-1abcdef/log")
            second = self.get("/api/sessions/sessao-1abcdef/log", cursor=first["next_cursor"])
        self.assertFalse(first["done"])  # a página cortou: ainda há linha
        self.assertEqual([l["text"] for l in second["lines"]], ["linha 2"])
        self.assertTrue(second["done"])

    def test_log_rodando_nao_termina(self) -> None:
        self.seed_session(status_running=True)
        self.write_log(1, mtime=NOW)
        self.assertFalse(self.get("/api/sessions/sessao-1abcdef/log")["done"])

    def test_log_gz_truncado_nao_e_500(self) -> None:
        self.seed_session()
        self.write_log(50)
        data = gzip.compress(open(self.log_path, "rb").read())
        os.remove(self.log_path)
        with open(self.log_path + ".gz", "wb") as fh:
            fh.write(data[: len(data) // 2])
        client = self.client()
        response = client.get("/api/sessions/sessao-1abcdef/log", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["done"])
        self.assertEqual(response.json()["lines"], [])
        download = client.get("/api/sessions/sessao-1abcdef/log/download", headers=AUTH)
        self.assertEqual(download.status_code, 200)
        self.assertTrue(log_line(0).encode().startswith(download.content[:10]) or download.content == b"")

    def test_log_cursor_negativo_422(self) -> None:
        self.seed_session()
        response = self.client().get("/api/sessions/sessao-1abcdef/log?cursor=-1", headers=AUTH)
        self.assertEqual(response.status_code, 422)

    def test_log_fora_do_dir_404(self) -> None:
        self.seed_session(log_path=os.path.join(self.log_dir, "..", "fora.jsonl"))
        with open(os.path.join(self.dir, "fora.jsonl"), "w") as fh:
            fh.write(log_line(0))
        client = self.client()
        self.assertEqual(client.get("/api/sessions/sessao-1abcdef/log", headers=AUTH).status_code, 404)
        self.assertEqual(client.get("/api/sessions/sessao-1abcdef/log/download", headers=AUTH).status_code, 404)

    def test_log_apagado(self) -> None:
        self.seed_session()
        self.assertEqual(
            self.get("/api/sessions/sessao-1abcdef/log"), {"lines": [], "next_cursor": 0, "done": True}
        )

    def test_sem_log_path(self) -> None:
        self.seed_session(log_path=None)
        self.assertEqual(
            self.get("/api/sessions/sessao-1abcdef/log"), {"lines": [], "next_cursor": 0, "done": True}
        )

    def test_download_gz(self) -> None:
        self.seed_session()
        self.write_log(3)
        original = open(self.log_path, "rb").read()
        with open(self.log_path, "rb") as src, gzip.open(self.log_path + ".gz", "wb") as dst:
            dst.write(src.read())
        os.remove(self.log_path)
        response = self.client().get("/api/sessions/sessao-1abcdef/log/download", headers=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, original)
        self.assertTrue(response.headers["content-type"].startswith("application/x-ndjson"))
        self.assertEqual(
            response.headers["content-disposition"],
            'attachment; filename="PER-1-implement_issue-sessao-1.jsonl"',
        )

    def test_download_jsonl(self) -> None:
        self.seed_session(status_running=True)
        self.write_log(2)
        response = self.client().get("/api/sessions/sessao-1abcdef/log/download", headers=AUTH)
        self.assertEqual(response.content, open(self.log_path, "rb").read())

    def test_download_sem_auth_401(self) -> None:
        self.seed_session()
        self.assertEqual(self.client().get("/api/sessions/sessao-1abcdef/log/download").status_code, 401)

    def test_download_arquivo_ausente_404(self) -> None:
        self.seed_session()
        response = self.client().get("/api/sessions/sessao-1abcdef/log/download", headers=AUTH)
        self.assertEqual(response.status_code, 404)

    def test_404(self) -> None:
        client = self.client()
        for path in ("/api/sessions/nada", "/api/sessions/nada/log", "/api/sessions/nada/log/download"):
            with self.subTest(path):
                self.assertEqual(client.get(path, headers=AUTH).status_code, 404)
        self.assertFalse(os.path.exists(self.db))


def digest(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def listing(directory: str) -> set[str]:
    found = set()
    for root, _, files in os.walk(directory):
        for name in files:
            if not name.endswith(("-wal", "-shm")):
                found.add(os.path.relpath(os.path.join(root, name), directory))
    return found


class ReadOnlyTest(UiApiTestCase):
    def test_get_nao_altera_banco(self) -> None:
        os.makedirs(os.path.join(self.log_dir, "d"))
        log_path = os.path.join(self.log_dir, "d", "s1.jsonl")
        with open(log_path, "w") as fh:
            fh.write(log_line(0))
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", now=ago(hours=1).isoformat())],
            sessions=[session_record("s1", "a", recorded_at=ago(hours=1).isoformat())],
            events=[question_event("q1", "a")],
            logs=[session_log("s1", "a", log_path=log_path, finished_at=None)],
            tests=[test_run("t1", "a")],
            merges=[("a", "PER-1", ago(hours=1).isoformat())],
        )
        WebhookStore(self.db).touch(ago(hours=1))
        self.temporal = FakeVisibilityClient(
            [fake_execution("implement-issue-a", "r1", RUNNING, ago(hours=2), stage="implement")]
        )
        client = self.client()
        before = (digest(self.db), listing(self.dir), os.path.getmtime(self.db))
        for path in ("/api/header", "/api/health", "/api/overview", "/api/executions",
                     "/api/executions?period=14d&state=running", "/api/search?q=PER",
                     "/api/executions/PER-1", "/api/sessions/s1", "/api/sessions/s1/log",
                     "/api/sessions/s1/log/download", "/api/sessions/t1"):
            with self.subTest(path):
                self.assertEqual(client.get(path, headers=AUTH).status_code, 200)
        self.assertEqual((digest(self.db), listing(self.dir), os.path.getmtime(self.db)), before)


if __name__ == "__main__":
    unittest.main()
