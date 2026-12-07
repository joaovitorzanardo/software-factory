import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime

from software_factory.orchestration.models import PullRecord
from software_factory.orchestration.token_store import ReviewRoundRecord, TokenStore
from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui import reads
from software_factory.ui.usage_reads import (
    load_sessions,
    merged_between,
    question_reasons_between,
    questions_between,
    review_rounds_between,
    total_costs,
)

from tests.ui_fixtures import issue_snapshot, question_event, seed, session_record

START = datetime(2026, 12, 1, tzinfo=UTC)
END = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)

# Banco da v3: `sessions` sem `provider`, `session_kind` e `round`; sem `review_rounds`,
# `issue_merges` e `events`.
OLD_DDL = """
CREATE TABLE sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL);
INSERT INTO sessions VALUES ('s1', 'abc', 'implement', 'implement-issue-abc', 'r1', 'implement_fix',
    1, '2026-12-02T10:00:00+00:00', 'm', 1, 1, 2, 3, 4, 0.5);
"""


def review_round(issue_id: str, round: int, recorded_at: str) -> ReviewRoundRecord:
    return ReviewRoundRecord(
        issue_id, f"review-issue-{issue_id}", "r1", round, recorded_at, 0, 0, 0, 0, 0
    )


class UsageReadsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "token_usage.db")


class LoadSessionsTest(UsageReadsTestCase):
    def test_sessoes_no_periodo(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("fora-antes", "a", recorded_at="2026-11-30T23:59:00+00:00"),
                session_record(
                    "dentro", "a", recorded_at="2026-12-02T10:00:00+00:00", kind="implement",
                    round=2, provider="codex", cost_usd=None,
                ),  # fmt: skip
                session_record("fora-fim", "a", recorded_at=END.isoformat()),
            ],
        )
        with reads.readonly(self.db) as conn:
            sessions = load_sessions(conn, START, END)
        self.assertEqual([s.key for s in sessions], ["dentro"])
        session = sessions[0]
        self.assertEqual(session.kind, "implement")
        self.assertEqual(session.round, 2)
        self.assertEqual(session.provider, "codex")
        self.assertIsNone(session.cost_usd)
        self.assertEqual(session.tokens, TokenCounts(10, 20, 30, 40))
        self.assertEqual(session.issue_id, "a")
        self.assertEqual(session.stage, "implement")
        self.assertEqual(session.activity, "implement_issue")
        self.assertEqual(session.recorded_at, datetime(2026, 12, 2, 10, 0, tzinfo=UTC))

    def test_recorded_at_invalido_ignorado(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("vazio", "a", recorded_at=""),
                session_record("lixo", "a", recorded_at="ontem"),
            ],
        )
        with reads.readonly(self.db) as conn:
            self.assertEqual(load_sessions(conn, START, END), [])


class TotalCostsTest(UsageReadsTestCase):
    def test_total_costs_todas_as_datas(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("a1", "a", recorded_at="2026-11-10T10:00:00+00:00", cost_usd=1.0),
                session_record("a2", "a", recorded_at="2026-12-02T10:00:00+00:00", cost_usd=0.5),
                session_record("b1", "b", recorded_at="2026-12-02T10:00:00+00:00", cost_usd=None),
            ],
        )
        with reads.readonly(self.db) as conn:
            self.assertEqual(total_costs(conn, ["a", "b"]), {"a": 1.5, "b": None})
            self.assertEqual(total_costs(conn, ["a"]), {"a": 1.5})
            self.assertEqual(total_costs(conn, []), {})


class MergedBetweenTest(UsageReadsTestCase):
    def test_merged_between(self) -> None:
        inside = "2026-12-03T10:00:00+00:00"

        def merged_pull(issue_id: str) -> PullRecord:
            return PullRecord(issue_id, f"https://github.com/o/r/pull/{issue_id}", "merged")

        seed(
            self.db,
            issues=[
                issue_snapshot("b", "PER-2", now=inside, pull=merged_pull("b")),
                issue_snapshot("c", "PER-3", now=inside, pull=merged_pull("c")),
            ],
            merges=[
                ("a", "PER-1", inside),
                ("c", "PER-3", "2026-11-20T10:00:00+00:00"),
            ],
        )
        with reads.readonly(self.db) as conn:
            self.assertEqual(merged_between(conn, START, END), {"a", "b"})


class RoundsAndQuestionsTest(UsageReadsTestCase):
    def test_rodadas_e_perguntas(self) -> None:
        seed(
            self.db,
            events=[
                question_event("q1", "a", created_at="2026-12-02T10:00:00+00:00"),
                question_event("q2", "a", created_at="2026-12-03T10:00:00+00:00"),
                question_event("q3", "a", created_at="2026-11-20T10:00:00+00:00"),
                question_event("f1", "a", kind="failure", created_at="2026-12-03T10:00:00+00:00"),
            ],
        )
        store = TokenStore(self.db)
        store.record_review_round(review_round("a", 1, "2026-12-02T10:00:00+00:00"))
        store.record_review_round(review_round("a", 2, "2026-12-03T10:00:00+00:00"))
        store.record_review_round(review_round("a", 3, "2026-11-20T10:00:00+00:00"))
        # Fecha uma das perguntas: abertas e fechadas contam.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE events SET closed_at = ? WHERE key = 'q1'", (END.isoformat(),))
        with reads.readonly(self.db) as conn:
            self.assertEqual(review_rounds_between(conn, START, END), {"a": 2})
            self.assertEqual(questions_between(conn, START, END), {"a": 2})

    def test_rodadas_tabela_vazia(self) -> None:
        TokenStore(self.db)
        with reads.readonly(self.db) as conn:
            self.assertEqual(review_rounds_between(conn, START, END), {})


class QuestionReasonsTest(UsageReadsTestCase):
    def test_motivos_das_perguntas(self) -> None:
        seed(
            self.db,
            events=[
                question_event(
                    "q1", "a", created_at="2026-12-02T10:00:00+00:00", reason="sensitive_merge"
                ),
                question_event("q2", "a", created_at="2026-12-03T10:00:00+00:00", reason=None),
                question_event("q3", "a", created_at="2026-11-20T10:00:00+00:00"),
                question_event("f1", "a", kind="failure", created_at="2026-12-03T11:00:00+00:00"),
            ],
        )
        with reads.readonly(self.db) as conn:
            self.assertEqual(
                question_reasons_between(conn, START, END), {"a": ["sensitive_merge", None]}
            )

    def test_motivos_banco_antigo(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        with reads.readonly(self.db) as conn:
            self.assertEqual(question_reasons_between(conn, START, END), {})

    def test_motivos_banco_sem_reason(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TABLE events(key TEXT, issue_id TEXT, kind TEXT, created_at TEXT)")
            conn.execute(
                "INSERT INTO events VALUES ('q1', 'a', 'question', '2026-12-02T10:00:00+00:00')"
            )
        with reads.readonly(self.db) as conn:
            self.assertEqual(question_reasons_between(conn, START, END), {"a": [None]})


class OldDatabaseTest(UsageReadsTestCase):
    def test_banco_antigo(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        with reads.readonly(self.db) as conn:
            sessions = load_sessions(conn, START, END)
            self.assertEqual(len(sessions), 1)
            self.assertIsNone(sessions[0].kind)
            self.assertIsNone(sessions[0].round)
            self.assertEqual(sessions[0].provider, "claude")
            self.assertEqual(sessions[0].activity, "implement_fix")
            self.assertEqual(total_costs(conn, ["abc"]), {"abc": 0.5})
            self.assertIsNone(review_rounds_between(conn, START, END))
            self.assertEqual(merged_between(conn, START, END), set())
            self.assertEqual(questions_between(conn, START, END), {})


class MissingDatabaseTest(UsageReadsTestCase):
    def test_banco_ausente(self) -> None:
        with reads.readonly(self.db) as conn:
            self.assertIsNone(conn)
            self.assertEqual(load_sessions(conn, START, END), [])
            self.assertEqual(total_costs(conn, ["a"]), {})
            self.assertEqual(merged_between(conn, START, END), set())
            self.assertIsNone(review_rounds_between(conn, START, END))
            self.assertEqual(questions_between(conn, START, END), {})
        self.assertFalse(os.path.exists(self.db))


if __name__ == "__main__":
    unittest.main()
