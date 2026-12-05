import sqlite3
import tempfile
import unittest
from pathlib import Path

from software_factory.orchestration.event_store import EventStore
from software_factory.orchestration.models import ExecutionEvent
from software_factory.orchestration.token_store import SCHEMA_VERSION, TokenStore


def event(**overrides) -> ExecutionEvent:
    fields = dict(
        key="k1", issue_id="issue-1", workflow_id="implement-issue-issue-1", run_id="run-1",
        level="WARNING", kind="question", text="Qual abordagem?",
        created_at="2026-12-05T10:00:00+00:00",
    )
    fields.update(overrides)
    return ExecutionEvent(**fields)


class EventStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = str(Path(self._tmp.name) / "events.db")
        self.store = EventStore(self.path)

    def test_record_question_and_read_back(self) -> None:
        self.store.record(event(
            reason="sensitive_merge", files=("CLAUDE.md", ".factory.toml"), sha="abc",
            comment_id="c-1", expires_at="2026-12-12T10:00:00+00:00",
        ))
        rows = self.store.open_questions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["files"], ["CLAUDE.md", ".factory.toml"])
        self.assertEqual(rows[0]["sha"], "abc")
        self.assertEqual(rows[0]["comment_id"], "c-1")
        self.assertIsNone(rows[0]["closed_at"])

    def test_answer_closes_question(self) -> None:
        self.store.record(event())
        self.store.record(event(
            key="a1", level="INFO", kind="answer", text="Use A", question_key="k1",
            created_at="2026-12-05T12:00:00+00:00",
        ))
        self.assertEqual(self.store.open_questions(), [])
        question = next(r for r in self.store.issue_events("issue-1") if r["key"] == "k1")
        self.assertEqual(question["closed_at"], "2026-12-05T12:00:00+00:00")

    def test_stopped_closes_open_questions_of_workflow(self) -> None:
        for kind, level in (("stopped", "INFO"), ("failure", "ERROR"), ("merged", "INFO")):
            with self.subTest(kind=kind):
                store = EventStore(str(Path(self._tmp.name) / f"{kind}.db"))
                store.record(event(key="q1", run_id="run-1"))
                store.record(event(key="q2", run_id="run-2"))
                store.record(event(key="q3", workflow_id="other"))
                store.record(event(
                    key="e1", level=level, kind=kind, text="fim", run_id=None,
                    created_at="2026-12-05T13:00:00+00:00",
                ))
                self.assertEqual([r["key"] for r in store.open_questions()], ["q3"])
                closed = [r for r in store.issue_events("issue-1") if r["key"] in ("q1", "q2")]
                self.assertEqual(
                    [r["closed_at"] for r in closed], ["2026-12-05T13:00:00+00:00"] * 2)

    def test_same_created_at_keeps_insertion_order(self) -> None:
        for key in ("b", "a", "c"):
            self.store.record(event(key=key))
        self.assertEqual([r["key"] for r in self.store.issue_events("issue-1")], ["b", "a", "c"])
        self.assertEqual([r["key"] for r in self.store.open_questions()], ["b", "a", "c"])

    def test_record_is_idempotent(self) -> None:
        self.store.record(event())
        self.store.record(event())
        self.assertEqual(len(self.store.issue_events("issue-1")), 1)
        answer = event(key="a1", level="INFO", kind="answer", question_key="k1",
                       created_at="2026-12-05T12:00:00+00:00")
        self.store.record(answer)
        self.store.record(event(key="a1", level="INFO", kind="answer", question_key="k1",
                                created_at="2026-12-05T15:00:00+00:00"))
        question = next(r for r in self.store.issue_events("issue-1") if r["key"] == "k1")
        self.assertEqual(question["closed_at"], "2026-12-05T12:00:00+00:00")
        self.assertEqual(len(self.store.issue_events("issue-1")), 2)

    def test_coexists_with_token_store(self) -> None:
        for order in ("token_first", "event_first"):
            with self.subTest(order=order):
                path = str(Path(self._tmp.name) / f"{order}.db")
                if order == "token_first":
                    TokenStore(path)
                    EventStore(path)
                else:
                    EventStore(path)
                    TokenStore(path)
                conn = sqlite3.connect(path)
                self.addCleanup(conn.close)
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
