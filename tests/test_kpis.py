import contextlib
import sqlite3
import io
import os
import tempfile
import unittest

from software_factory.orchestration.kpis import (
    IssueKpi,
    cost_by_kind,
    issue_kpis,
    main,
    render,
    summarize,
)
from software_factory.orchestration.token_store import ReviewRoundRecord, SessionRecord, TokenStore
from software_factory.orchestration.token_usage import SessionUsage, TokenCounts


def session(
    key: str,
    issue_id: str,
    cost: float | None,
    recorded_at: str = "2026-12-01T10:00:00+00:00",
    kind: str | None = "implement",
) -> SessionRecord:
    usage = SessionUsage(TokenCounts(10, 1, 0, 0), cost, "m", True, ())
    return SessionRecord(
        key, issue_id, "implement", f"implement-issue-{issue_id}", "run", "act", 1,
        recorded_at, usage, "claude", kind=kind,
    )  # fmt: skip


def review_round(
    issue_id: str,
    round: int,
    run_id: str = "r1",
    recorded_at: str = "2026-12-01T11:00:00+00:00",
    **counts: int,
) -> ReviewRoundRecord:
    values = {"fix": 0, "ask": 0, "issue": 0, "note": 0, "reject": 0, **counts}
    return ReviewRoundRecord(
        issue_id, f"review-issue-{issue_id}", run_id, round, recorded_at, **values
    )


V3_SCHEMA = """
CREATE TABLE sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL,
    provider TEXT NOT NULL DEFAULT 'claude', failover_from TEXT);
PRAGMA user_version = 3;
"""


class TestKpis(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "tokens.db")
        self.store = TokenStore(self.path)

    def only(self, since: str | None = None) -> IssueKpi:
        (kpi,) = issue_kpis(self.path, since)
        return kpi

    def test_issue_kpis_merged_issue(self) -> None:
        self.store.record(session("a", "i1", 0.10))
        self.store.record(session("b", "i1", 0.20))
        self.store.record(session("c", "i1", None))
        self.store.record_review_round(review_round("i1", 1, fix=2, reject=1))
        self.store.record_review_round(review_round("i1", 2, note=1))
        self.store.record_merge("i1", "ENG-1", "2026-12-01T12:00:00+00:00")
        kpi = self.only()
        self.assertEqual(kpi.identifier, "ENG-1")
        self.assertEqual(kpi.sessions, 3)
        assert kpi.cost_usd is not None
        self.assertAlmostEqual(kpi.cost_usd, 0.30)
        self.assertTrue(kpi.merged)
        self.assertEqual(kpi.review_rounds, 2)
        self.assertIs(kpi.first_round_approved, False)
        self.assertEqual((kpi.findings, kpi.rejected), (4, 1))
        assert kpi.reject_pct is not None
        self.assertAlmostEqual(kpi.reject_pct, 0.25)

    def test_first_round_approved(self) -> None:
        self.store.record(session("a", "i1", 0.10))
        self.store.record_review_round(review_round("i1", 1, issue=1))
        self.assertIs(self.only().first_round_approved, True)

    def test_first_round_uses_oldest_run(self) -> None:
        self.store.record(session("a", "i1", 0.10))
        self.store.record_review_round(
            review_round("i1", 1, run_id="r2", recorded_at="2026-12-02T10:00:00+00:00", fix=1)
        )
        self.store.record_review_round(
            review_round("i1", 1, run_id="r1", recorded_at="2026-12-01T10:00:00+00:00")
        )
        self.assertIs(self.only().first_round_approved, True)

    def test_reviews_without_round_one(self) -> None:
        self.store.record(session("a", "i1", 0.10))
        self.store.record_review_round(review_round("i1", 2))
        self.assertIs(self.only().first_round_approved, False)

    def test_issue_without_cost_or_review(self) -> None:
        self.store.record(session("a", "issue-sem-custo", None))
        kpi = self.only()
        self.assertIsNone(kpi.cost_usd)
        self.assertIsNone(kpi.first_round_approved)
        self.assertIsNone(kpi.reject_pct)
        self.assertFalse(kpi.merged)
        summary = summarize([kpi])
        self.assertIsNone(summary.cost_per_merged_usd)
        self.assertIsNone(summary.rounds_per_issue)
        self.assertIsNone(summary.first_round_approval)
        self.assertIsNone(summary.reject_pct)
        (line,) = [l for l in render([kpi], summary, []).splitlines() if "issue-se" in l]
        self.assertEqual(line.split(), ["issue-se", "-", "não", "0", "-", "-"])

    def test_summarize(self) -> None:
        merged = IssueKpi("i1", "ENG-1", 2, 1.0, True, 2, False, 3, 1)
        open_ = IssueKpi("i2", None, 4, 3.0, False, 1, True, 0, 0)
        no_review = IssueKpi("i3", None, 1, 0.5, False, 0, None, 0, 0)
        summary = summarize([merged, open_, no_review])
        self.assertEqual((summary.issues, summary.merged), (3, 1))
        self.assertEqual(summary.cost_per_merged_usd, 1.0)
        self.assertEqual(summary.rounds_per_issue, 1.5)
        self.assertEqual(summary.first_round_approval, 0.5)
        assert summary.reject_pct is not None
        self.assertAlmostEqual(summary.reject_pct, 1 / 3)

    def test_since_filters_by_first_session(self) -> None:
        self.store.record(session("a", "old", 0.1, "2026-11-20T10:00:00+00:00"))
        self.store.record(session("b", "old", 0.1, "2026-12-03T10:00:00+00:00"))
        self.store.record(session("c", "new", 0.1, "2026-12-02T10:00:00+00:00"))
        self.assertEqual([k.issue_id for k in issue_kpis(self.path, "2026-12-01")], ["new"])
        self.assertEqual([k.issue_id for k in issue_kpis(self.path)], ["old", "new"])

    def test_cost_by_kind_includes_unknown(self) -> None:
        self.store.record(session("a", "i1", 0.1, kind="triage"))
        self.store.record(session("b", "i1", 0.2, kind="triage"))
        self.store.record(session("c", "i1", 0.05, kind=None))
        rows = cost_by_kind(self.path)
        self.assertEqual([(k, n) for k, n, _ in rows], [("triage", 2), ("desconhecido", 1)])
        self.assertAlmostEqual(rows[0][2] or 0, 0.3)

    def test_v3_database_without_new_tables(self) -> None:
        self.store.record(session("a", "i1", 0.1))
        conn = sqlite3.connect(self.path)
        conn.execute("DROP TABLE review_rounds")
        conn.execute("DROP TABLE issue_merges")
        conn.commit()
        conn.close()
        kpi = self.only()
        self.assertEqual((kpi.merged, kpi.review_rounds), (False, 0))

    def test_unmigrated_v3_database(self) -> None:
        # Banco de produção antes do primeiro worker v4: sem as colunas e sem as tabelas novas.
        path = os.path.join(os.path.dirname(self.path), "v3.db")
        conn = sqlite3.connect(path)
        conn.executescript(V3_SCHEMA)
        conn.execute(
            "INSERT INTO sessions(key, issue_id, stage, recorded_at, cost_usd)"
            " VALUES ('a', 'i1', 'plan', '2026-12-01T10:00:00+00:00', 0.5)"
        )
        conn.commit()
        conn.close()
        (kpi,) = issue_kpis(path)
        self.assertEqual((kpi.cost_usd, kpi.merged, kpi.review_rounds), (0.5, False, 0))
        self.assertEqual(cost_by_kind(path), [("desconhecido", 1, 0.5)])

    def test_main_missing_db(self) -> None:
        missing = os.path.join(os.path.dirname(self.path), "nao-existe.db")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(main(["--db", missing]), 1)
        self.assertFalse(os.path.exists(missing))
        self.assertIn(missing, stderr.getvalue())

    def test_main_prints_table(self) -> None:
        self.store.record(session("a", "i1", 0.10))
        self.store.record_merge("i1", "ENG-1", "2026-12-01T12:00:00+00:00")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--db", self.path]), 0)
        text = out.getvalue()
        self.assertIn("ENG-1", text)
        self.assertIn("US$ 0,10", text)
        self.assertIn("Resumo", text)
        self.assertIn("implement", text)


if __name__ == "__main__":
    unittest.main()
