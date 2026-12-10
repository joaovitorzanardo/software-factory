import hashlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from software_factory.api import create_private_app
from software_factory.config import Settings
from software_factory.orchestration.metadata import ProjectSnapshot
from software_factory.orchestration.models import PullRecord
from software_factory.orchestration.token_usage import TokenCounts, WindowSample
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui.http_api import UiBackend

from tests.ui_fixtures import (
    FakeVisibilityClient,
    issue_snapshot,
    question_event,
    seed,
    session_record,
)

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
P1 = ProjectSnapshot("p1", "Proj", "PER", None, None)
P2 = ProjectSnapshot("p2", "Outro", "OUT", None, None)

OLD_DDL = """
CREATE TABLE sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL);
INSERT INTO sessions VALUES ('s1', 'abc', 'implement', 'implement-issue-abc', 'r1', 'implement_fix',
    1, '2026-12-04T10:00:00+00:00', 'm', 1, 1, 2, 3, 4, 0.5);
"""


def ago(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat()


def digest(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class UsageApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.db = os.path.join(tmp.name, "token_usage.db")
        self.now = NOW

    def client(self) -> TestClient:
        # O ProvidersBackend cria as tabelas dele ao montar o app; num banco à parte, o da UI
        # continua ausente nos testes de "sem banco".
        providers_db = os.path.join(self.dir, "providers.db")
        settings = Settings(linear_webhook_secret="s", api_token=TOKEN, token_usage_db=providers_db)
        backend = UiBackend(
            db_path=self.db,
            log_dir=os.path.join(self.dir, "session-logs"),
            temporal_ui_url="http://ui:8233",
            webhook_store=WebhookStore(self.db),
            clock=lambda: self.now,
        )
        app = create_private_app(settings, temporal_client=FakeVisibilityClient(), ui_backend=backend)
        return TestClient(app)

    def get(self, path: str, **params) -> dict:
        response = self.client().get(path, headers=AUTH, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()


class AuthTest(UsageApiTestCase):
    def test_sem_token_401(self) -> None:
        for path in ("/api/usage", "/api/usage/issues"):
            with self.subTest(path):
                self.assertEqual(self.client().get(path).status_code, 401)


class UsageTest(UsageApiTestCase):
    def test_usage(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1", project=P1),
                issue_snapshot("b", "OUT-1", project=P2, type="bug"),
            ],
            sessions=[
                session_record("a1", "a", recorded_at=ago(days=2), cost_usd=1.0),
                session_record("a2", "a", stage="plan", recorded_at=ago(days=10), cost_usd=0.5),
                session_record("b1", "b", recorded_at=ago(days=5), cost_usd=2.0),
                session_record("old", "a", recorded_at=ago(days=40), cost_usd=9.0),
            ],
        )
        body = self.get("/api/usage")
        self.assertEqual(
            body["period"], {"start": ago(days=30), "end": NOW.isoformat()}
        )
        self.assertEqual(body["cards"]["cost"]["cost_usd"], 3.5)
        self.assertEqual([p["project"]["id"] for p in body["by_project"]], ["p2", "p1"])
        self.assertEqual([p["issues"] for p in body["by_project"]], [1, 1])
        self.assertEqual(len(body["options"]["projects"]), 2)
        self.assertEqual([k["stage"] for k in body["by_kind"]], ["plan", "implement"])
        self.assertEqual(len(body["token_mix"]), 2)

        body = self.get("/api/usage", project="p1")
        self.assertEqual(body["cards"]["cost"]["cost_usd"], 1.5)
        self.assertEqual(len(body["by_project"]), 1)
        self.assertEqual(len(body["options"]["projects"]), 2)

        body = self.get("/api/usage", type="BUG")
        self.assertEqual(body["cards"]["cost"]["cost_usd"], 2.0)

        body = self.get("/api/usage", period="week")
        self.assertEqual(body["cards"]["cost"]["cost_usd"], 3.0)

    def test_usage_textos(self) -> None:
        heavy = TokenCounts(1, 1, 1, 10)
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", project=P1)],
            sessions=[
                session_record(
                    "a1", "a", activity="implement_plan", recorded_at=ago(days=2), tokens=heavy
                ),
                session_record(
                    "a2", "a", activity="implement_fix", recorded_at=ago(days=2), tokens=heavy
                ),
            ],
        )
        body = self.get("/api/usage")
        self.assertTrue(body["summary"].startswith("Implementation takes"), body["summary"])
        self.assertIsNotNone(body["notes"]["by_kind"])
        self.assertIsNotNone(body["notes"]["token_mix"])

    def test_usage_textos_com_filtro(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1", project=P1),
                issue_snapshot("b", "OUT-1", project=P2),
            ],
            sessions=[
                session_record("a1", "a", recorded_at=ago(days=2), cost_usd=1.0),
                session_record("b1", "b", recorded_at=ago(days=2), cost_usd=2.0),
            ],
        )
        self.assertIn("most expensive project", self.get("/api/usage")["summary"])
        self.assertNotIn("most expensive project", self.get("/api/usage", project="p1")["summary"])

    def test_usage_textos_periodo_vazio(self) -> None:
        seed(self.db, sessions=[session_record("a1", "a", recorded_at=ago(days=10))])
        body = self.get("/api/usage", period="today")
        self.assertIsNone(body["summary"])
        self.assertEqual(body["notes"], {"by_kind": None, "token_mix": None})

    def test_usage_window(self) -> None:
        resets = int((NOW + timedelta(hours=2)).timestamp())
        seed(
            self.db,
            sessions=[session_record("s1", windows=(WindowSample(resets, 0.5, 0.85),))],
        )
        self.assertEqual(
            self.get("/api/usage")["cards"]["window"],
            {
                "utilization": 0.85,
                "resets_at": (NOW + timedelta(hours=2)).isoformat(),
                "alert": True,
                "alert_at": 0.8,
            },
        )

    def test_cost_per_merged_usa_custo_total(self) -> None:
        pull = PullRecord("a", "https://github.com/o/r/pull/1", "merged")
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", now=ago(days=2), pull=pull)],
            sessions=[
                session_record("a1", "a", recorded_at=ago(days=40), cost_usd=1.0),
                session_record("a2", "a", recorded_at=ago(days=3), cost_usd=0.5),
            ],
        )
        cards = self.get("/api/usage")["cards"]
        self.assertEqual(cards["cost_per_merged_issue"], {"cost_usd": 1.5, "merged": 1})
        self.assertEqual(cards["cost"]["cost_usd"], 0.5)


class IssuesTest(UsageApiTestCase):
    def test_issues_paginadas(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1"),
                issue_snapshot("b", "PER-2"),
                issue_snapshot("c", "PER-3"),
            ],
            sessions=[
                session_record("a1", "a", recorded_at=ago(days=1), cost_usd=3.0),
                session_record("b1", "b", recorded_at=ago(days=1), cost_usd=2.0),
                session_record("c1", "c", recorded_at=ago(days=1), cost_usd=1.0),
            ],
            events=[question_event("q1", "c", created_at=ago(days=1))],
        )
        body = self.get("/api/usage/issues", page=2, page_size=2)
        self.assertEqual(
            (body["total"], body["page"], body["page_size"], body["median_usd"]), (3, 2, 2, 2.0)
        )
        self.assertEqual([item["identifier"] for item in body["items"]], ["PER-3"])
        item = body["items"][0]
        self.assertEqual((item["cost"]["cost_usd"], item["median_multiple"]), (1.0, 0.5))
        self.assertEqual((item["questions"], item["rounds"], item["title"]), (1, 0, "Uma issue"))

        body = self.get("/api/usage/issues")
        self.assertEqual([item["identifier"] for item in body["items"]], ["PER-1", "PER-2", "PER-3"])

    def test_issues_drivers(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1")],
            sessions=[
                session_record("a1", "a", activity="implement_fix", recorded_at=ago(days=1)),
                session_record("a2", "a", activity="implement_fix", recorded_at=ago(days=1)),
            ],
            events=[
                question_event("q1", "a", created_at=ago(days=1), reason="sensitive_merge"),
            ],
        )
        body = self.get("/api/usage/issues")
        self.assertEqual(
            body["items"][0]["drivers"],
            ["2 red-test fix attempts", "Sensitive file change needed confirmation before merge"],
        )


class ParamsTest(UsageApiTestCase):
    def test_parametros_invalidos(self) -> None:
        client = self.client()
        cases = [
            ("/api/usage", {"period": "xyz"}),
            ("/api/usage", {"period": "range"}),
            ("/api/usage/issues", {"period": "xyz"}),
            ("/api/usage/issues", {"period": "range", "to": "2026-12-01"}),
            ("/api/usage/issues", {"page": 0}),
            ("/api/usage/issues", {"page_size": 101}),
        ]
        for path, params in cases:
            with self.subTest(path=path, params=params):
                response = client.get(path, headers=AUTH, params=params)
                self.assertEqual(response.status_code, 422, response.text)

    def test_range(self) -> None:
        seed(self.db, sessions=[session_record("s1", recorded_at="2026-11-02T10:00:00+00:00")])
        body = self.get("/api/usage", period="range", **{"from": "2026-11-01", "to": "2026-11-03"})
        self.assertEqual(body["cards"]["cost"]["cost_usd"], 0.5)


class EmptyTest(UsageApiTestCase):
    def test_sem_banco(self) -> None:
        body = self.get("/api/usage")
        self.assertIsNone(body["cards"]["cost"]["cost_usd"])
        self.assertEqual(body["cards"]["cost_per_merged_issue"], {"cost_usd": None, "merged": 0})
        self.assertIsNone(body["cards"]["window"])
        self.assertEqual(body["by_project"], [])
        self.assertEqual(body["by_kind"], [])
        self.assertEqual(body["token_mix"], [])
        self.assertEqual(body["options"], {"projects": [], "types": [], "epics": []})
        self.assertIsNone(body["summary"])
        self.assertEqual(body["notes"], {"by_kind": None, "token_mix": None})
        body = self.get("/api/usage/issues")
        self.assertEqual((body["items"], body["total"], body["median_usd"]), ([], 0, None))
        self.assertFalse(os.path.exists(self.db))

    def test_banco_antigo(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        body = self.get("/api/usage")
        self.assertEqual(body["by_kind"][0]["kinds"][0]["kind"], "fix")
        body = self.get("/api/usage/issues")
        self.assertEqual(body["items"][0]["identifier"], "abc")
        self.assertEqual(body["items"][0]["rounds"], 0)
        self.assertEqual(body["items"][0]["fixes"], 1)


class ReadOnlyTest(UsageApiTestCase):
    def test_get_nao_altera_banco(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1", now=ago(hours=1))],
            sessions=[session_record("s1", "a", recorded_at=ago(hours=1))],
            events=[question_event("q1", "a", created_at=ago(hours=1))],
            merges=[("a", "PER-1", ago(hours=1))],
        )
        client = self.client()
        before = (digest(self.db), os.path.getmtime(self.db))
        for path in ("/api/usage", "/api/usage?project=p1&type=feature&epic=PER-9&period=14d",
                     "/api/usage/issues", "/api/usage/issues?project=p1&period=today&page=2"):
            with self.subTest(path):
                self.assertEqual(client.get(path, headers=AUTH).status_code, 200)
        self.assertEqual((digest(self.db), os.path.getmtime(self.db)), before)


if __name__ == "__main__":
    unittest.main()
