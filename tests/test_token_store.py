import dataclasses
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from software_factory.orchestration.token_store import (
    SCHEMA_VERSION,
    ReviewRoundRecord,
    SessionRecord,
    TokenStore,
)
from software_factory.orchestration.token_usage import (
    IssueUsage,
    SessionUsage,
    TokenCounts,
    WindowSample,
    session_share,
)


def usage(
    tokens: int = 10,
    cost: float | None = None,
    complete: bool = True,
    windows: tuple[WindowSample, ...] = (),
) -> SessionUsage:
    return SessionUsage(TokenCounts(tokens, 1, 2, 3), cost, "claude-x", complete, windows)


def record(
    key: str, stage: str, session: SessionUsage, issue_id: str = "i1", provider: str = "claude"
) -> SessionRecord:
    return SessionRecord(
        key, issue_id, stage, f"{stage}-issue-{issue_id}", f"run-{key}", "act", 1,
        "2026-11-18T10:00:00Z", session, provider,
    )  # fmt: skip


def epoch(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


V1_SCHEMA = """
CREATE TABLE sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL);
CREATE TABLE session_windows(
    session_key TEXT, resets_at INTEGER, util_first REAL, util_last REAL,
    PRIMARY KEY (session_key, resets_at));
"""

V3_SCHEMA = """
CREATE TABLE sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL,
    provider TEXT NOT NULL DEFAULT 'claude', failover_from TEXT);
CREATE TABLE session_windows(
    session_key TEXT, resets_at INTEGER, util_first REAL, util_last REAL,
    provider TEXT NOT NULL DEFAULT 'claude',
    PRIMARY KEY (session_key, resets_at));
CREATE INDEX sessions_issue ON sessions(issue_id);
"""


class TestTokenStore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = str(Path(self._tmp.name) / "t.db")
        self.store = TokenStore(self.path)

    def test_new_database_has_schema_version(self) -> None:
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)

    def test_accumulates_sessions_per_stage(self) -> None:
        self.store.record(record("a", "implement", usage(10)))
        self.store.record(record("b", "implement", usage(20)))
        self.store.record(record("c", "plan", usage(5)))
        result = self.store.issue_usage("i1")
        self.assertEqual(list(result.stages), ["plan", "implement"])
        implement = result.stages["implement"]
        self.assertEqual(implement.tokens, TokenCounts(30, 2, 4, 6))
        self.assertEqual(implement.sessions, 2)
        assert result.total is not None
        self.assertEqual(result.total.sessions, 3)
        self.assertEqual(result.total.tokens.input_tokens, 35)

    def test_rerun_accumulates(self) -> None:
        self.store.record(record("a", "plan", usage(10)))
        self.store.record(record("b", "plan", usage(7)))
        self.assertEqual(self.store.issue_usage("i1").stages["plan"].tokens.input_tokens, 17)

    def test_cost_none_when_no_session_has_cost(self) -> None:
        self.store.record(record("a", "plan", usage()))
        result = self.store.issue_usage("i1")
        self.assertIsNone(result.stages["plan"].cost_usd)
        assert result.total is not None
        self.assertIsNone(result.total.cost_usd)

    def test_cost_sums_known_costs(self) -> None:
        self.store.record(record("a", "plan", usage(cost=0.5)))
        self.store.record(record("b", "plan", usage(cost=0.25)))
        self.store.record(record("c", "plan", usage()))
        self.assertAlmostEqual(self.store.issue_usage("i1").stages["plan"].cost_usd or 0, 0.75)

    def test_partial_flag(self) -> None:
        self.store.record(record("a", "plan", usage()))
        self.store.record(record("b", "implement", usage(complete=False)))
        result = self.store.issue_usage("i1")
        self.assertFalse(result.stages["plan"].partial)
        self.assertTrue(result.stages["implement"].partial)
        assert result.total is not None
        self.assertTrue(result.total.partial)

    def test_share_from_windows(self) -> None:
        w1 = WindowSample(100, 0.10, 0.20)
        w2 = WindowSample(100, 0.20, 0.35)
        w3 = WindowSample(200, 0.0, 0.05)
        self.store.record(record("a", "implement", usage(windows=(w1,))))
        self.store.record(record("b", "implement", usage(windows=(w2,))))
        self.store.record(record("c", "plan", usage(windows=(w3,))))
        self.store.record(record("d", "review", usage()))
        result = self.store.issue_usage("i1")
        [(provider, share)] = result.stages["implement"].shares
        self.assertEqual(provider, "claude")
        self.assertAlmostEqual(share, session_share([w1, w2]) or 0)
        self.assertEqual(result.stages["review"].shares, ())
        assert result.total is not None
        [(_, total_share)] = result.total.shares
        self.assertAlmostEqual(total_share, session_share([w1, w2, w3]) or 0)

    def test_records_provider(self) -> None:
        self.store.record(record("a", "plan", usage(), provider="codex"))
        self.assertEqual(self.store.issue_usage("i1").stages["plan"].providers, ("codex",))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT provider FROM sessions").fetchone()[0], "codex")

    def test_share_per_provider(self) -> None:
        w_claude = WindowSample(100, 0.10, 0.13)
        w_codex = WindowSample(100, 0.01, 0.02)
        self.store.record(record("a", "implement", usage(windows=(w_claude,))))
        self.store.record(record("b", "implement", usage(windows=(w_codex,)), provider="codex"))
        stage = self.store.issue_usage("i1").stages["implement"]
        self.assertEqual(stage.providers, ("claude", "codex"))
        self.assertEqual([p for p, _ in stage.shares], ["claude", "codex"])
        self.assertAlmostEqual(stage.shares[0][1], 0.03)
        self.assertAlmostEqual(stage.shares[1][1], 0.01)

    def test_migrates_v1_database(self) -> None:
        path = str(Path(self._tmp.name) / "v1.db")
        conn = sqlite3.connect(path)
        conn.executescript(V1_SCHEMA)
        conn.execute(
            "INSERT INTO sessions(key, issue_id, stage, complete, input_tokens, output_tokens,"
            " cache_creation_tokens, cache_read_tokens) VALUES ('old','i1','plan',1,1,1,1,1)"
        )
        conn.execute("INSERT INTO session_windows VALUES ('old', 100, 0.1, 0.2)")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()
        TokenStore(path)
        store = TokenStore(path)
        stage = store.issue_usage("i1").stages["plan"]
        self.assertEqual(stage.providers, ("claude",))
        conn = sqlite3.connect(path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(session_windows)")]
        self.assertIn("provider", columns)

    def test_failover_from_round_trip_and_migration(self) -> None:
        path = str(Path(self._tmp.name) / "v2.db")
        TokenStore(path)
        conn = sqlite3.connect(path)
        conn.execute("ALTER TABLE sessions DROP COLUMN failover_from")
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
        conn.close()
        store = TokenStore(path)
        store.record(dataclasses.replace(record("a", "implement", usage()), provider="codex", failover_from="claude"))
        store.record(record("b", "implement", usage()))
        conn = sqlite3.connect(path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        rows = conn.execute("SELECT key, provider, failover_from FROM sessions ORDER BY key").fetchall()
        self.assertEqual(rows, [("a", "codex", "claude"), ("b", "claude", None)])

    def test_records_kind_and_round(self) -> None:
        self.store.record(dataclasses.replace(record("k1", "review", usage()), kind="triage", round=2))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(
            conn.execute("SELECT session_kind, round FROM sessions").fetchone(), ("triage", 2)
        )

    def test_kind_and_round_default_to_null(self) -> None:
        self.store.record(record("k1", "review", usage()))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(
            conn.execute("SELECT session_kind, round FROM sessions").fetchone(), (None, None)
        )

    def test_migrates_v3_database_keeping_rows(self) -> None:
        path = str(Path(self._tmp.name) / "v3.db")
        conn = sqlite3.connect(path)
        conn.executescript(V3_SCHEMA)
        conn.execute(
            "INSERT INTO sessions(key, issue_id, stage, complete, input_tokens, output_tokens,"
            " cache_creation_tokens, cache_read_tokens, cost_usd)"
            " VALUES ('old','i1','plan',1,1,1,1,1,0.5)"
        )
        conn.execute("PRAGMA user_version = 3")
        conn.commit()
        conn.close()
        TokenStore(path)
        TokenStore(path)
        conn = sqlite3.connect(path)
        self.addCleanup(conn.close)
        self.assertEqual(
            conn.execute("SELECT key, cost_usd, session_kind, round FROM sessions").fetchall(),
            [("old", 0.5, None, None)],
        )
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"review_rounds", "issue_merges"} <= tables)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)

    def test_records_auth_kind(self) -> None:
        self.store.record(dataclasses.replace(record("k1", "plan", usage()), auth_kind="api_key"))
        self.store.record(record("k2", "plan", usage()))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(
            conn.execute("SELECT key, auth_kind FROM sessions ORDER BY key").fetchall(),
            [("k1", "api_key"), ("k2", None)],
        )

    def test_migrates_v4_database_adding_auth_kind(self) -> None:
        # Banco v4: cria pelo store atual, tira a coluna e volta o user_version.
        path = str(Path(self._tmp.name) / "v4.db")
        TokenStore(path).record(record("old", "plan", usage()))
        conn = sqlite3.connect(path)
        conn.execute("ALTER TABLE sessions DROP COLUMN auth_kind")
        conn.execute("PRAGMA user_version = 4")
        conn.commit()
        conn.close()
        TokenStore(path)
        TokenStore(path)  # idempotente
        conn = sqlite3.connect(path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT key, auth_kind FROM sessions").fetchall(), [("old", None)])
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 5)

    def test_review_round_same_key_replaces(self) -> None:
        def round_record(fix: int) -> ReviewRoundRecord:
            return ReviewRoundRecord(
                issue_id="i1", workflow_id="review-issue-i1", run_id="r1", round=1,
                recorded_at="2026-12-04T10:00:00Z", fix=fix, ask=0, issue=0, note=0, reject=0,
            )  # fmt: skip

        self.store.record_review_round(round_record(2))
        self.store.record_review_round(round_record(0))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT round, fix FROM review_rounds").fetchall(), [(1, 0)])

    def test_record_merge_is_idempotent(self) -> None:
        self.store.record_merge("i1", "ENG-1", "2026-12-04T10:00:00Z")
        self.store.record_merge("i1", "ENG-1", "2026-12-04T11:00:00Z")
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(
            conn.execute("SELECT issue_id, identifier, recorded_at FROM issue_merges").fetchall(),
            [("i1", "ENG-1", "2026-12-04T10:00:00Z")],
        )

    def test_record_is_idempotent_by_key(self) -> None:
        w = WindowSample(100, 0.1, 0.2)
        self.store.record(record("a", "plan", usage(windows=(w,))))
        self.store.record(record("a", "plan", usage(windows=(w,))))
        result = self.store.issue_usage("i1")
        self.assertEqual(result.stages["plan"].sessions, 1)
        self.assertEqual(result.stages["plan"].tokens.input_tokens, 10)

    def test_run_usage_filters_by_run(self) -> None:
        def run_record(key: str, run_id: str, cost: float) -> SessionRecord:
            return dataclasses.replace(
                record(key, "implement", usage(cost=cost)),
                workflow_id="implement-issue-1",
                run_id=run_id,
            )

        self.store.record(run_record("a", "r1", 0.50))
        self.store.record(run_record("b", "r1", 0.25))
        self.store.record(run_record("c", "r0", 9.0))
        result = self.store.run_usage("implement-issue-1", "r1")
        assert result is not None
        self.assertAlmostEqual(result.cost_usd or 0, 0.75)
        self.assertEqual(result.sessions, 2)
        self.assertIsNone(self.store.run_usage("x", "y"))

    def test_run_usage_without_cost_counts_zero(self) -> None:
        window = WindowSample(100, 0.10, 0.30)
        self.store.record(record("a", "implement", usage(windows=(window,))))
        result = self.store.run_usage("implement-issue-i1", "run-a")
        assert result is not None
        self.assertIsNone(result.cost_usd)
        [(provider, share)] = result.shares
        self.assertEqual(provider, "claude")
        self.assertAlmostEqual(share, 0.20)

    def test_run_usage_share_ignores_consumption_between_sessions(self) -> None:
        # Entre as sessões, outro workflow (ou o usuário) levou a janela de 15% a 60%.
        def run_record(key: str, window: WindowSample) -> SessionRecord:
            return dataclasses.replace(
                record(key, "implement", usage(windows=(window,))),
                workflow_id="implement-issue-1",
                run_id="r1",
            )

        self.store.record(run_record("a", WindowSample(100, 0.10, 0.15)))
        self.store.record(run_record("b", WindowSample(100, 0.60, 0.62)))
        result = self.store.run_usage("implement-issue-1", "r1")
        assert result is not None
        [(provider, share)] = result.shares
        self.assertEqual(provider, "claude")
        self.assertAlmostEqual(share, 0.07)

    def test_empty_issue(self) -> None:
        self.assertEqual(self.store.issue_usage("nope"), IssueUsage(stages={}, total=None))

    def test_other_issue_not_mixed(self) -> None:
        self.store.record(record("a", "plan", usage(), issue_id="i1"))
        self.store.record(record("b", "plan", usage(), issue_id="i2"))
        assert self.store.issue_usage("i1").total is not None
        self.assertEqual(self.store.issue_usage("i1").total.sessions, 1)

    def _window(self, key: str, resets_at: int, last: float, provider: str = "claude") -> None:
        self.store.record(
            record(key, "plan", usage(windows=(WindowSample(resets_at, 0.1, last),)), provider=provider)
        )

    def test_latest_window_picks_highest_resets_at_then_highest_util(self) -> None:
        self._window("a", 2000, 0.3)
        self._window("b", 2000, 0.5)
        self._window("c", 1000, 0.9)
        self.assertEqual(self.store.latest_window("claude", epoch(1500)), WindowSample(2000, 0.1, 0.5))

    def test_latest_window_ignores_other_provider(self) -> None:
        self._window("a", 2000, 0.3)
        self._window("b", 3000, 0.8, provider="codex")
        self.assertEqual(self.store.latest_window("claude", epoch(1500)), WindowSample(2000, 0.1, 0.3))

    def test_latest_window_none_when_reset_passed(self) -> None:
        self._window("a", 2000, 0.3)
        self.assertIsNone(self.store.latest_window("claude", epoch(2000)))

    def test_latest_window_none_without_samples(self) -> None:
        self.assertIsNone(self.store.latest_window("claude", epoch(1500)))

    def test_persists_across_instances(self) -> None:
        self.store.record(record("a", "plan", usage(42)))
        other = TokenStore(self.path)
        self.assertEqual(other.issue_usage("i1").stages["plan"].tokens.input_tokens, 42)


if __name__ == "__main__":
    unittest.main()
