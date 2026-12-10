import os
import tempfile
import unittest

from fastapi.testclient import TestClient
from temporalio.exceptions import WorkflowAlreadyStartedError

from software_factory.api import create_app, create_private_app
from software_factory.config import Settings
from software_factory.orchestration.reconcile_workflow import ReconcileIssuesWorkflow
from tests.test_webhook import FakeTemporalClient


def run_app(temporal: FakeTemporalClient) -> int:
    """Sobe o app (o `with` roda o lifespan) e devolve o status do /health."""
    app = create_app(Settings(linear_webhook_secret="s"), temporal_client=temporal)
    with TestClient(app) as client:
        return client.get("/health").status_code


class TestStartupReconcile(unittest.TestCase):
    def test_startup_starts_reconcile(self) -> None:
        temporal = FakeTemporalClient()
        self.assertEqual(run_app(temporal), 200)
        ((args, kwargs),) = temporal.started
        self.assertIs(args[0], ReconcileIssuesWorkflow.run)
        self.assertEqual(args[1].trigger_labels, ("bug", "feature"))
        self.assertEqual(kwargs["id"], "reconcile-issues")
        self.assertEqual(kwargs["task_queue"], "software-factory")

    def test_startup_survives_already_started(self) -> None:
        temporal = FakeTemporalClient(WorkflowAlreadyStartedError("reconcile-issues", "x"))
        self.assertEqual(run_app(temporal), 200)

    def test_startup_survives_temporal_error(self) -> None:
        self.assertEqual(run_app(FakeTemporalClient(RuntimeError("temporal fora"))), 200)


TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class TestAppSplit(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = Settings(
            linear_webhook_secret="s",
            api_token=TOKEN,
            token_usage_db=os.path.join(tmp.name, "t.db"),
            # Sem build da SPA, mesmo que exista frontend/dist na máquina: estes testes são só da API.
            ui_dist_dir=os.path.join(tmp.name, "sem-dist"),
        )

    def test_publico_nao_serve_api(self) -> None:  # critério 1 e contrato da PER-53
        client = TestClient(create_app(self.settings, temporal_client=FakeTemporalClient()))
        for method, path in (
            ("GET", "/api/header"),
            ("GET", "/api/providers"),
            ("POST", "/api/session"),
            ("GET", "/api/projects"),
            ("GET", "/api/usage"),
            ("POST", "/api/executions/PER-1/answer"),
            ("POST", "/api/executions/PER-1/stop"),
            ("POST", "/api/executions/PER-1/approve-merge"),
            ("GET", "/docs"),
            ("GET", "/redoc"),
            ("GET", "/openapi.json"),
        ):
            with self.subTest(path=path):
                self.assertEqual(client.request(method, path, headers=AUTH).status_code, 404)

    def test_privado_exige_token(self) -> None:
        with self.assertRaises(ValueError):
            create_private_app(Settings(linear_webhook_secret="s"))

    def test_privado_nao_inicia_reconciliacao(self) -> None:
        temporal = FakeTemporalClient()
        with TestClient(create_private_app(self.settings, temporal_client=temporal)):
            pass
        self.assertEqual(temporal.started, [])

    def test_privado_nao_serve_docs(self) -> None:
        client = TestClient(create_private_app(self.settings, temporal_client=FakeTemporalClient()))
        for path in ("/docs", "/redoc", "/openapi.json"):
            with self.subTest(path=path):
                self.assertEqual(client.get(path, headers=AUTH).status_code, 404)

    def test_privado_nao_serve_webhook_nem_health(self) -> None:
        client = TestClient(create_private_app(self.settings, temporal_client=FakeTemporalClient()))
        self.assertEqual(client.post("/webhooks/linear", content=b"{}").status_code, 404)
        self.assertEqual(client.get("/health").status_code, 404)
