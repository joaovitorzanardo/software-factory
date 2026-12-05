import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime

from software_factory.orchestration.log_store import TestRunStatus
from software_factory.orchestration.metadata import ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.models import EventKind, PullRecord, RepoTarget
from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.projects_reads import (
    ProjectRow,
    answer_times,
    first_test_status,
    load_projects,
    merge_times,
    session_costs,
)
from software_factory.ui.reads import readonly
from tests.ui_fixtures import (
    issue_snapshot,
    question_event,
    seed,
    session_record,
    test_run,
)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


class ProjectsReadsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "token_usage.db")

    def test_banco_ausente(self) -> None:
        with readonly(self.db) as conn:
            self.assertEqual(load_projects(conn), {})
            self.assertEqual(session_costs(conn, utc(2026, 1, 1)), [])
            self.assertEqual(merge_times(conn), {})
            self.assertEqual(first_test_status(conn), {})
            self.assertEqual(answer_times(conn), {})
        self.assertFalse(os.path.exists(self.db))

    def test_load_projects(self) -> None:
        seed(self.db, issues=[issue_snapshot(repo="o/r")])
        MetadataStore(self.db).upsert_project(
            ProjectSnapshot("p1", "Proj", "PER", "desc", "https://linear.app/x/project/p1"),
            RepoTarget("o/r", "make test", default_branch="main"),
            ("feature", "bug"),
            "2026-12-05T10:00:00+00:00",
        )
        with readonly(self.db) as conn:
            projects = load_projects(conn)
        self.assertEqual(
            projects,
            {
                "p1": ProjectRow(
                    "p1", "Proj", "PER", "desc", "https://linear.app/x/project/p1",
                    "o/r", "main", "make test", ("bug", "feature"),
                )  # fmt: skip
            },
        )

    def test_trigger_labels_invalido(self) -> None:
        seed(self.db, issues=[issue_snapshot()])
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE projects SET trigger_labels = 'x{'")
        with readonly(self.db) as conn:
            self.assertEqual(load_projects(conn)["p1"].trigger_labels, ())

    def test_session_costs_desde(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("s1", recorded_at="2026-12-01T10:00:00+00:00"),
                session_record(
                    "s2", recorded_at="2026-12-05T10:00:00+00:00", cost_usd=None, provider="codex"
                ),
                session_record("s3", recorded_at="2026-12-05T11:00:00+00:00", stage="plan"),
            ],
        )
        with readonly(self.db) as conn:
            costs = session_costs(conn, utc(2026, 12, 3))
        costs.sort(key=lambda c: c.recorded_at)
        self.assertEqual(len(costs), 2)
        self.assertEqual(costs[0].issue_id, "abc")
        self.assertEqual(costs[0].stage, "implement")
        self.assertEqual(costs[0].recorded_at, utc(2026, 12, 5, 10))
        self.assertEqual(costs[0].tokens, TokenCounts(10, 20, 30, 40))
        self.assertIsNone(costs[0].cost_usd)
        self.assertEqual((costs[1].stage, costs[1].cost_usd), ("plan", 0.5))

    def test_merge_times(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1"),
                issue_snapshot(
                    "b", "PER-2", now="2026-12-03T09:00:00+00:00",
                    pull=PullRecord("b", "https://github.com/o/r/pull/2", "merged"),
                ),  # fmt: skip
                issue_snapshot(
                    "c", "PER-3", pull=PullRecord("c", "https://github.com/o/r/pull/3", "open")
                ),
            ],
            merges=[("a", "PER-1", "2026-12-04T10:00:00+00:00")],
        )
        with readonly(self.db) as conn:
            times = merge_times(conn)
        self.assertEqual(times, {"a": utc(2026, 12, 4, 10), "b": utc(2026, 12, 3, 9)})

    def test_first_test_status(self) -> None:
        seed(
            self.db,
            tests=[
                test_run(
                    "t2", started_at="2026-12-05T11:00:00+00:00",
                    finished_at="2026-12-05T11:05:00+00:00", status=TestRunStatus.FAILED,
                ),  # fmt: skip
                test_run(
                    "t1", started_at="2026-12-05T10:00:00+00:00",
                    finished_at="2026-12-05T10:05:00+00:00", status=TestRunStatus.PASSED,
                ),  # fmt: skip
            ],
        )
        with readonly(self.db) as conn:
            self.assertEqual(first_test_status(conn), {"abc": "passed"})

    def test_answer_times(self) -> None:
        seed(
            self.db,
            events=[
                question_event("q1"),
                question_event(
                    "a1", kind=EventKind.ANSWER.value,
                    question_key="q1", created_at="2026-12-05T11:00:00+00:00",
                ),  # fmt: skip
            ],
        )
        with readonly(self.db) as conn:
            self.assertEqual(answer_times(conn), {"abc": [utc(2026, 12, 5, 11)]})

    def test_banco_antigo(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TABLE projects(project_id TEXT PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO projects VALUES ('p1', 'Proj')")
            conn.execute(
                "CREATE TABLE sessions(key TEXT, issue_id TEXT, stage TEXT, recorded_at TEXT,"
                " input_tokens INTEGER, output_tokens INTEGER, cache_creation_tokens INTEGER,"
                " cache_read_tokens INTEGER, cost_usd REAL)"
            )
            conn.execute(
                "INSERT INTO sessions VALUES ('s1','abc','plan','2026-12-05T10:00:00+00:00',"
                "1,2,3,4,0.1)"
            )
            conn.execute(
                "INSERT INTO sessions VALUES ('s2','abc','plan','não é data',1,2,3,4,0.1)"
            )
        with readonly(self.db) as conn:
            self.assertEqual(load_projects(conn), {"p1": ProjectRow("p1", "Proj")})
            costs = session_costs(conn, utc(2026, 12, 1))
        self.assertEqual([(c.tokens, c.cost_usd) for c in costs], [(TokenCounts(1, 2, 3, 4), 0.1)])


if __name__ == "__main__":
    unittest.main()
