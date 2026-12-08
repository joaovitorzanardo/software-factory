import sqlite3
import tempfile
import unittest
from pathlib import Path

from software_factory.orchestration.log_store import (
    LogStore,
    SessionLogEnd,
    SessionLogStart,
    SessionStatus,
    TestRunEnd,
    TestRunStart,
    TestRunStatus,
)
from software_factory.orchestration.token_store import SCHEMA_VERSION, TokenStore


def session_start(**overrides) -> SessionLogStart:
    fields = dict(
        key="k1", issue_id="PER-1", stage="plan", workflow_id="plan-1", run_id="r1",
        activity="run_plan", attempt=1, kind="plan", round=None, provider="claude",
        model="claude-x", started_at="2026-12-04T10:00:00Z",
        log_path="/logs/k1.jsonl", raw_path="/logs/k1.raw.jsonl",
    )
    fields.update(overrides)
    return SessionLogStart(**fields)


class LogStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "factory.db")
        self.store = LogStore(self.path)

    def row(self, table: str, key_col: str, key: str) -> sqlite3.Row:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(
                f"SELECT * FROM {table} WHERE {key_col} = ?", (key,)
            ).fetchone()
        finally:
            conn.close()

    def test_start_session_inserts_running_row(self) -> None:
        self.store.start_session(session_start())
        row = self.row("session_logs", "session_key", "k1")
        self.assertEqual(row["status"], "running")
        self.assertIsNone(row["finished_at"])
        self.assertEqual(row["issue_id"], "PER-1")
        self.assertEqual(row["session_kind"], "plan")
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["model"], "claude-x")
        self.assertEqual(row["log_path"], "/logs/k1.jsonl")
        self.assertEqual(row["raw_path"], "/logs/k1.raw.jsonl")
        self.assertEqual(row["started_at"], "2026-12-04T10:00:00Z")

    def test_start_session_same_key_ignored(self) -> None:
        self.store.start_session(session_start())
        self.store.start_session(session_start(provider="codex"))
        self.assertEqual(self.row("session_logs", "session_key", "k1")["provider"], "claude")

    def test_finish_session_updates_row(self) -> None:
        self.store.start_session(session_start())
        self.store.finish_session(
            SessionLogEnd(
                key="k1", finished_at="2026-12-04T10:05:00Z", status=SessionStatus.COMPLETED,
                log_path="/logs/k1.jsonl.gz", raw_path="/logs/k1.raw.jsonl.gz",
                skills=("writing-plans",), outputs=("docs/x.md",), model=None, error="boom",
            )
        )
        row = self.row("session_logs", "session_key", "k1")
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["finished_at"], "2026-12-04T10:05:00Z")
        self.assertEqual(row["log_path"], "/logs/k1.jsonl.gz")
        self.assertEqual(row["raw_path"], "/logs/k1.raw.jsonl.gz")
        self.assertEqual(row["skills"], '["writing-plans"]')
        self.assertEqual(row["outputs"], '["docs/x.md"]')
        self.assertEqual(row["error"], "boom")
        self.assertEqual(row["model"], "claude-x")

    def test_test_run_start_and_finish(self) -> None:
        self.store.start_test_run(
            TestRunStart(
                key="t1", issue_id="PER-1", stage="implement", workflow_id="implement-1",
                run_id="r1", activity="run_tests", attempt=1, command="pytest",
                started_at="2026-12-04T10:00:00Z", log_path="/logs/t1.jsonl",
            )
        )
        row = self.row("test_runs", "key", "t1")
        self.assertEqual(row["status"], "running")
        self.assertEqual(row["command"], "pytest")
        self.store.finish_test_run(
            TestRunEnd(
                key="t1", finished_at="2026-12-04T10:00:12Z", duration_s=12.5,
                status=TestRunStatus.FAILED, exit_code=1, failing_count=2,
                failure_summary="test_a: boom", log_path="/logs/t1.jsonl.gz",
            )
        )
        row = self.row("test_runs", "key", "t1")
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["exit_code"], 1)
        self.assertEqual(row["failing_count"], 2)
        self.assertEqual(row["failure_summary"], "test_a: boom")
        self.assertEqual(row["duration_s"], 12.5)
        self.assertEqual(row["log_path"], "/logs/t1.jsonl.gz")

    def test_test_run_round_gravado(self) -> None:
        self.store.start_test_run(
            TestRunStart(
                key="t2", issue_id="PER-1", stage="review", workflow_id="review-issue-1",
                run_id="r1", activity="run_tests", attempt=1, command="pytest",
                started_at="2026-12-04T10:00:00Z", log_path=None, round=2,
            )
        )
        self.assertEqual(self.row("test_runs", "key", "t2")["round"], 2)

    def test_adiciona_round_em_test_runs_antigo(self) -> None:
        path = str(Path(self.path).with_name("old.db"))
        conn = sqlite3.connect(path)
        conn.execute(
            "CREATE TABLE test_runs(key TEXT PRIMARY KEY, issue_id TEXT, stage TEXT,"
            " workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, command TEXT,"
            " started_at TEXT, finished_at TEXT, duration_s REAL, exit_code INTEGER,"
            " status TEXT NOT NULL, failing_count INTEGER, failure_summary TEXT, log_path TEXT)"
        )
        conn.commit()
        conn.close()
        LogStore(path)
        LogStore(path)
        conn = sqlite3.connect(path)
        self.addCleanup(conn.close)
        columns = [r[1] for r in conn.execute("PRAGMA table_info(test_runs)")]
        self.assertEqual(columns.count("round"), 1)

    def test_shares_database_with_token_store(self) -> None:
        for first, second in ((TokenStore, LogStore), (LogStore, TokenStore)):
            with self.subTest(first=first.__name__):
                with tempfile.TemporaryDirectory() as tmp:
                    path = str(Path(tmp) / "db.sqlite")
                    first(path)
                    second(path)
                    conn = sqlite3.connect(path)
                    try:
                        version = conn.execute("PRAGMA user_version").fetchone()[0]
                        tables = {
                            r[0] for r in conn.execute(
                                "SELECT name FROM sqlite_master WHERE type='table'"
                            )
                        }
                    finally:
                        conn.close()
                    self.assertEqual(version, SCHEMA_VERSION)
                    self.assertTrue({"sessions", "session_logs", "test_runs"} <= tables)


if __name__ == "__main__":
    unittest.main()
