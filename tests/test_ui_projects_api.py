import hashlib
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from temporalio.client import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode

from software_factory.api import create_app, create_private_app
from software_factory.config import Settings
from software_factory.linear.client import LinearClient
from software_factory.orchestration.metadata import ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui.http_api import UiBackend
from software_factory.ui.projects_api import build_projects_router
from software_factory.ui.up_next import UpNext
from tests.test_ui_up_next import node
from tests.ui_fixtures import (
    FakeVisibilityClient,
    fake_execution,
    issue_snapshot,
    question_event,
    seed,
    session_record,
)

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
RUNNING = WorkflowExecutionStatus.RUNNING
OTHER = ProjectSnapshot("p2", "Outro", "OUT", None, None)


def ago(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat()


def rpc_error() -> RPCError:
    return RPCError("fora", RPCStatusCode.UNAVAILABLE, b"")


def digest(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class ProjectsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.db = os.path.join(tmp.name, "token_usage.db")
        self.temporal = FakeVisibilityClient()
        self.linear_calls: list[httpx.Request] = []
        self.linear_status = 200
        self.linear_nodes = [node("PER-10", priority=1), node("PER-11", priority=2)]

    def linear(self, request: httpx.Request) -> httpx.Response:
        self.linear_calls.append(request)
        if self.linear_status != 200:
            return httpx.Response(self.linear_status, json={})
        return httpx.Response(200, json={"data": {"issues": {"nodes": self.linear_nodes}}})

    def up_next(self) -> UpNext:
        client = LinearClient("k", transport=httpx.MockTransport(self.linear))
        return UpNext(client, {"feature"}, clock=lambda: NOW)

    def client(self, up_next: UpNext | None | str = "default") -> TestClient:
        backend = UiBackend(
            db_path=self.db,
            log_dir=os.path.join(self.dir, "logs"),
            temporal_ui_url="http://ui:8233",
            webhook_store=WebhookStore(self.db),
            clock=lambda: NOW,
        )
        app = FastAPI()
        app.state.temporal = self.temporal
        chosen = self.up_next() if up_next == "default" else up_next
        app.include_router(build_projects_router(TOKEN, backend, chosen))
        return TestClient(app)

    def get(self, client: TestClient, path: str, **params) -> dict:
        response = client.get(path, headers=AUTH, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def seed_two_projects(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("abc", "PER-1", now=ago(days=1)),
                issue_snapshot("def", "OUT-1", project=OTHER, now=ago(days=1)),
            ],
            sessions=[
                session_record("s1", "abc", recorded_at=ago(days=1)),
                session_record("s2", "def", recorded_at=ago(days=2)),
                session_record("s3", "def", recorded_at=ago(days=2), provider="codex", cost_usd=None),
            ],
        )

    def test_sem_token_401(self) -> None:
        self.assertEqual(self.client().get("/api/projects").status_code, 401)

    def test_montado_no_app(self) -> None:
        providers_db = os.path.join(self.dir, "providers.db")
        settings = Settings(linear_webhook_secret="s", api_token=TOKEN, token_usage_db=providers_db)
        for factory, expected in ((create_private_app, 200), (create_app, 404)):
            with self.subTest(app=factory.__name__):
                app = factory(settings, temporal_client=FakeVisibilityClient())
                response = TestClient(app).get("/api/projects", headers=AUTH)
                self.assertEqual(response.status_code, expected)

    def test_lista(self) -> None:
        self.seed_two_projects()
        self.temporal = FakeVisibilityClient(
            [fake_execution("implement-issue-abc", "r1", RUNNING, NOW - timedelta(hours=2),
                            stage="implement")]  # fmt: skip
        )
        body = self.get(self.client(), "/api/projects")
        self.assertTrue(body["temporal_available"])
        self.assertFalse(body["truncated"])
        self.assertEqual([c["id"] for c in body["items"]], ["p2", "p1"])
        by_id = {c["id"]: c for c in body["items"]}
        self.assertEqual(by_id["p1"]["running"], 1)
        self.assertEqual(by_id["p2"]["running"], 0)
        self.assertEqual(by_id["p2"]["tokens"]["total"], 200)
        self.assertEqual(by_id["p2"]["tokens"]["cost_usd"], 0.5)
        self.assertEqual(by_id["p1"]["last_activity"]["identifier"], "PER-1")

    def test_lista_options(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("abc", "PER-1", now=ago(days=1)),
                issue_snapshot("def", "OUT-1", project=OTHER, type="Bug", now=ago(days=1)),
                issue_snapshot("ghi", "SOLTA-1", project=None, type="chore", now=ago(days=1)),
                issue_snapshot("old", "PER-9", type="antigo", now=ago(days=30)),
            ],
        )
        body = self.get(self.client(), "/api/projects")
        self.assertEqual(body["options"], {"types": ["Bug", "feature"]})
        filtered = self.get(self.client(), "/api/projects", type="bug")
        self.assertEqual(filtered["options"], {"types": ["Bug", "feature"]})

    def test_lista_filtros(self) -> None:
        self.seed_two_projects()
        client = self.client()
        self.assertEqual([c["id"] for c in self.get(client, "/api/projects", q="outr")["items"]], ["p2"])
        self.assertEqual(self.get(client, "/api/projects", state="running")["items"], [])

    def test_lista_temporal_fora(self) -> None:
        self.seed_two_projects()
        self.temporal = FakeVisibilityClient(error=rpc_error())
        body = self.get(self.client(), "/api/projects")
        self.assertFalse(body["temporal_available"])
        self.assertIsNone(body["items"][0]["running"])

    def test_lista_sem_banco(self) -> None:
        body = self.get(self.client(), "/api/projects")
        self.assertEqual(body["items"], [])
        self.assertFalse(os.path.exists(self.db))

    def test_parametros_invalidos(self) -> None:
        client = self.client()
        for params in ({"state": "xyz"}, {"period": "range"}, {"period": "mes"}):
            with self.subTest(params):
                self.assertEqual(client.get("/api/projects", headers=AUTH, params=params).status_code, 422)
        response = client.get("/api/projects/p1", headers=AUTH, params={"period": "range"})
        self.assertEqual(response.status_code, 422)

    def seed_merged(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("abc", "PER-1", now=ago(days=3), repo="o/r")],
            sessions=[session_record("s1", "abc", recorded_at=ago(days=2))],
            events=[
                question_event("q1", created_at=ago(days=2, hours=1)),
                question_event("a1", kind="answer", question_key="q1", created_at=ago(days=2)),
            ],
            merges=[("abc", "PER-1", ago(days=1))],
        )

    def test_detalhe(self) -> None:
        self.seed_merged()
        client = self.client()
        body = self.get(client, "/api/projects/p1")
        self.assertEqual(body["header"]["name"], "Proj")
        self.assertFalse(body["empty"])
        self.assertEqual(body["performance"]["merged"]["current"], 1)
        self.assertEqual(body["performance"]["human_interventions"]["current"], 1)
        self.assertEqual(body["performance"]["cost_per_merged_usd"]["current"], 0.5)
        self.assertEqual(body["about"]["links"]["repo"], "https://github.com/o/r")
        self.assertEqual([r["identifier"] for r in body["recent"]], ["PER-1"])
        self.assertEqual(body["recent"][0]["stages"]["implement"]["tokens"]["cost_usd"], 0.5)
        self.assertEqual(body["header"]["repo_url"], "https://github.com/o/r")
        self.assertEqual(body["header"]["running"], 0)
        self.assertTrue(body["temporal_available"])
        self.assertTrue(body["up_next"]["available"])
        self.assertEqual([i["identifier"] for i in body["up_next"]["items"]], ["PER-10", "PER-11"])
        self.assertEqual(body["up_next"]["total"], 2)
        self.get(client, "/api/projects/p1")
        self.assertEqual(len(self.linear_calls), 1)

    def test_detalhe_linear_fora(self) -> None:
        self.seed_merged()
        self.linear_status = 500
        body = self.get(self.client(), "/api/projects/p1")
        self.assertEqual(
            body["up_next"],
            {"available": False, "reason": "unavailable", "items": [],
             "fetched_at": NOW.isoformat(), "total": None},
        )  # fmt: skip

    def test_detalhe_temporal_fora(self) -> None:
        self.seed_merged()
        self.temporal = FakeVisibilityClient(error=rpc_error())
        body = self.get(self.client(), "/api/projects/p1")
        self.assertFalse(body["temporal_available"])
        self.assertEqual(body["performance"]["merged"]["current"], 1)

    def test_detalhe_sem_chave(self) -> None:
        self.seed_merged()
        body = self.get(self.client(up_next=None), "/api/projects/p1")
        self.assertEqual(body["up_next"]["reason"], "not_configured")
        self.assertFalse(body["up_next"]["available"])

    def test_detalhe_projeto_vazio_nao_chama_linear(self) -> None:
        self.seed_merged()
        MetadataStore(self.db).upsert_project(
            ProjectSnapshot("p3", "Vazio", "VAZ", None, None), None, (), ago(days=1)
        )
        body = self.get(self.client(), "/api/projects/p3")
        self.assertTrue(body["empty"])
        self.assertIsNone(body["up_next"])
        self.assertIsNone(body["performance"])
        self.assertEqual(self.linear_calls, [])

    def test_detalhe_404(self) -> None:
        client = self.client()
        self.assertEqual(client.get("/api/projects/p1", headers=AUTH).status_code, 404)
        self.seed_merged()
        self.assertEqual(client.get("/api/projects/nada", headers=AUTH).status_code, 404)

    def test_get_nao_escreve(self) -> None:
        self.seed_merged()
        client = self.client()
        before = (digest(self.db), os.path.getmtime(self.db))
        for path in ("/api/projects", "/api/projects/p1", "/api/projects?period=14d&state=merged"):
            with self.subTest(path):
                self.assertEqual(client.get(path, headers=AUTH).status_code, 200)
        self.assertEqual((digest(self.db), os.path.getmtime(self.db)), before)


if __name__ == "__main__":
    unittest.main()
