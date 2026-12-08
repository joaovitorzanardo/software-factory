import dataclasses
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime

from software_factory.orchestration.metadata import ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.token_usage import TokenCounts, WindowSample
from software_factory.orchestration.log_store import SessionStatus
from software_factory.orchestration.models import EventKind, PullRecord
from software_factory.ui.reads import (
    activity_times,
    cost_between,
    find_issue,
    last_event,
    last_tests,
    latest_window,
    linear_workspace_url,
    load_issues,
    load_usage,
    merges_between,
    open_question_count,
    open_questions,
    readonly,
    running_providers,
    search_issues,
    session_header,
    session_nodes,
    session_windows,
    test_nodes,
    tokens_json,
    workspace_counts,
)
from tests.ui_fixtures import (
    issue_snapshot,
    question_event,
    record_sessions,
    seed,
    session_log,
    session_record,
    test_run,
)


def epoch(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


class ReadTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.db = os.path.join(tmp.name, "token_usage.db")


class WindowTest(ReadTestCase):
    def test_banco_ausente(self) -> None:
        with readonly(self.db) as conn:
            self.assertIsNone(conn)
        self.assertFalse(os.path.exists(self.db))

    def seed_windows(self) -> None:
        record_sessions(
            self.db,
            session_record("s1", windows=(WindowSample(1000, 0.1, 0.4),)),
            session_record("s2", windows=(WindowSample(2000, 0.5, 0.85),)),
        )

    def test_janela_atual(self) -> None:
        self.seed_windows()
        with readonly(self.db) as conn:
            sample = latest_window(conn, "claude", epoch(1500))
        self.assertEqual((sample.resets_at, sample.last), (2000, 0.85))

    def test_janela_virada(self) -> None:
        self.seed_windows()
        with readonly(self.db) as conn:
            self.assertIsNone(latest_window(conn, "claude", epoch(2000)))

    def test_janela_sem_banco(self) -> None:
        with readonly(self.db) as conn:
            self.assertIsNone(latest_window(conn, "claude", epoch(0)))

    def test_workspace_counts(self) -> None:
        record_sessions(self.db, session_record("s1"), session_record("s2"))
        with readonly(self.db) as conn:
            self.assertEqual(workspace_counts(conn), (0, 2))

    def test_workspace_counts_com_projetos(self) -> None:
        MetadataStore(self.db)
        with readonly(self.db) as conn:
            self.assertEqual(workspace_counts(conn), (0, 0))
        with readonly(self.db) as conn:
            self.assertEqual(workspace_counts(None), (0, 0))


class TokensJsonTest(unittest.TestCase):
    def test_formato(self) -> None:
        self.assertEqual(
            tokens_json(TokenCounts(1, 2, 3, 4), 0.5),
            {"input": 1, "output": 2, "cache_write": 3, "cache_read": 4, "in": 8, "total": 10, "cost_usd": 0.5},
        )
        self.assertIsNone(tokens_json(TokenCounts(), None)["cost_usd"])

    def test_tokens_json_total_in(self) -> None:
        self.assertEqual(tokens_json(TokenCounts(1, 2, 3, 4), None)["in"], 8)


class IssueReadsTest(ReadTestCase):
    def test_issue_sem_metadado(self) -> None:
        seed(self.db, sessions=[session_record("s1", "abc")])
        with readonly(self.db) as conn:
            issue = load_issues(conn)["abc"]
        self.assertEqual((issue.identifier, issue.title, issue.project_name), ("abc", None, None))

    def test_issue_so_em_events_e_session_logs(self) -> None:
        seed(self.db, events=[question_event("q1", "ev")], logs=[session_log("l1", "lg")])
        with readonly(self.db) as conn:
            self.assertEqual(set(load_issues(conn)), {"ev", "lg"})

    def test_issue_com_projeto(self) -> None:
        pull = PullRecord("abc", "https://github.com/o/r/pull/7", "open")
        seed(self.db, issues=[issue_snapshot("abc", "PER-1", repo="o/r", default_branch="dev", pull=pull)])
        with readonly(self.db) as conn:
            issue = load_issues(conn)["abc"]
        self.assertEqual(issue.project_id, "p1")
        self.assertEqual(issue.project_name, "Proj")
        self.assertEqual(issue.default_branch, "dev")
        self.assertEqual(issue.repo, "o/r")
        self.assertEqual(issue.branch, "factory/PER-1")
        self.assertEqual((issue.pr_number, issue.pr_state), (7, "open"))
        self.assertEqual(issue.type, "feature")

    def test_load_issues_filtra_ids(self) -> None:
        seed(
            self.db,
            issues=[issue_snapshot("a", "PER-1"), issue_snapshot("b", "PER-2")],
            sessions=[session_record("s1", "c")],
        )
        with readonly(self.db) as conn:
            self.assertEqual(set(load_issues(conn, ["a", "c"])), {"a", "c"})

    def test_find_issue(self) -> None:
        seed(self.db, issues=[issue_snapshot("i7", "PER-7")], sessions=[session_record("s1", "abc")])
        with readonly(self.db) as conn:
            self.assertEqual(find_issue(conn, "per-7").issue_id, "i7")
            self.assertEqual(find_issue(conn, "i7").identifier, "PER-7")
            self.assertEqual(find_issue(conn, "abc").identifier, "abc")
            self.assertIsNone(find_issue(conn, "nada"))
        with readonly(self.db + "x") as conn:
            self.assertIsNone(find_issue(conn, "abc"))

    def test_blocked_by_e_metodo_do_merge(self) -> None:
        pull = PullRecord("a", "https://github.com/o/r/pull/7", "merged", "abc", "squash")
        seed(self.db, issues=[issue_snapshot("a", "PER-1", blocked_by=("ATL-131",), pull=pull)])
        with readonly(self.db) as conn:
            for issue in (load_issues(conn)["a"], find_issue(conn, "PER-1")):
                self.assertEqual(issue.blocked_by, ("ATL-131",))
                self.assertEqual(issue.pr_merge_method, "squash")

    def test_blocked_by_invalido_vira_vazio(self) -> None:
        # Review Focus 3
        seed(self.db, issues=[issue_snapshot("a", "PER-1", blocked_by=("ATL-131",))])
        for value in ("xx", "", '{"a": 1}'):
            with self.subTest(value=value), closing(sqlite3.connect(self.db)) as raw:
                raw.execute("UPDATE issues SET blocked_by = ?", (value,))
                raw.commit()
            with readonly(self.db) as conn:
                self.assertEqual(load_issues(conn)["a"].blocked_by, ())

    def test_issues_sem_colunas_novas(self) -> None:
        # Review Focus 2
        with closing(sqlite3.connect(self.db)) as raw:
            raw.execute("CREATE TABLE issues (issue_id TEXT, identifier TEXT, updated_at TEXT)")
            raw.execute("INSERT INTO issues VALUES ('a', 'PER-1', 't')")
            raw.commit()
        with readonly(self.db) as conn:
            issue = load_issues(conn)["a"]
        self.assertEqual(issue.blocked_by, ())
        self.assertIsNone(issue.pr_merge_method)

    def test_running_providers(self) -> None:
        seed(
            self.db,
            logs=[
                session_log("s1", "a", provider="claude", status=SessionStatus.COMPLETED),
                session_log(
                    "s2", "a", provider="codex", finished_at=None,
                    started_at="2026-12-05T11:00:00+00:00",
                ),
                session_log(
                    "s4", "a", provider="claude", finished_at=None,
                    started_at="2026-12-05T10:30:00+00:00",
                ),
                session_log("s3", "b", status=SessionStatus.COMPLETED),
            ],
        )
        with readonly(self.db) as conn:
            self.assertEqual(running_providers(conn), {"a": "codex"})
        with readonly(self.db + "x") as conn:
            self.assertEqual(running_providers(conn), {})

    def test_search(self) -> None:
        seed(
            self.db,
            issues=[
                issue_snapshot("a", "PER-1", "Arrumar login", now="2026-12-01T00:00:00+00:00"),
                issue_snapshot("b", "PER-12", "Outra", now="2026-12-03T00:00:00+00:00"),
                issue_snapshot("c", "PER-2", "Terceira"),
            ],
        )
        with readonly(self.db) as conn:
            self.assertEqual([i.identifier for i in search_issues(conn, "per-1")], ["PER-12", "PER-1"])
            self.assertEqual([i.identifier for i in search_issues(conn, "LOGIN")], ["PER-1"])
            self.assertEqual(search_issues(conn, "%"), [])
            self.assertEqual(search_issues(conn, "_"), [])
            self.assertEqual(len(search_issues(conn, "PER", limit=2)), 2)


class UsageReadsTest(ReadTestCase):
    def test_custo_codex_misturado(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("s1", "a", cost_usd=0.5),
                session_record("s2", "a", cost_usd=None, provider="codex"),
                session_record("s3", "a", cost_usd=0.25, stage="review"),
                session_record("s4", "b", cost_usd=None, provider="codex"),
            ],
        )
        with readonly(self.db) as conn:
            usage = load_usage(conn)
        self.assertEqual(usage["a"].usage.total.cost_usd, 0.75)
        self.assertEqual(usage["a"].usage.stages["implement"].cost_usd, 0.5)
        self.assertEqual(usage["a"].usage.total.tokens.total, 300)
        self.assertIsNone(usage["b"].usage.total.cost_usd)

    def test_fix_attempts_por_activity(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("s1", activity="implement_fix"),
                session_record("s2", activity="implement_fix"),
                session_record("s3", activity="implement_review_fix", stage="review"),
                session_record("s4", activity="implement_issue"),
            ],
        )
        with readonly(self.db) as conn:
            self.assertEqual(load_usage(conn)["abc"].fix_attempts, 3)

    def test_sessions_by_provider_e_rounds(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("s1", round=1, recorded_at="2026-12-05T10:00:00+00:00"),
                session_record("s2", round=3, recorded_at="2026-12-05T11:00:00+00:00"),
                session_record("s3", provider="codex", stage="plan"),
            ],
        )
        with readonly(self.db) as conn:
            row = load_usage(conn)["abc"]
        self.assertEqual(row.sessions_by_provider, {"claude": 2, "codex": 1})
        self.assertEqual(row.rounds, {"implement": 3})
        self.assertEqual(row.last_at, "2026-12-05T11:00:00+00:00")

    def test_window_shares(self) -> None:
        seed(
            self.db,
            sessions=[session_record("s1", windows=(WindowSample(1000, 0.1, 0.3),))],
        )
        with readonly(self.db) as conn:
            shares = load_usage(conn)["abc"].usage.total.shares
        self.assertEqual(shares[0][0], "claude")
        self.assertAlmostEqual(shares[0][1], 0.2)

    def test_load_usage_filtra_ids(self) -> None:
        seed(self.db, sessions=[session_record("s1", "a"), session_record("s2", "b")])
        with readonly(self.db) as conn:
            self.assertEqual(set(load_usage(conn, ["b"])), {"b"})

    def test_merges_e_custo_na_janela(self) -> None:
        merged = PullRecord("m2", "https://github.com/o/r/pull/2", "merged")
        seed(
            self.db,
            issues=[issue_snapshot("m2", "PER-2", now="2026-12-04T00:00:00+00:00", pull=merged)],
            merges=[
                ("m1", "PER-1", "2026-12-03T00:00:00+00:00"),
                ("m3", "PER-3", "2026-11-01T00:00:00+00:00"),
            ],
            sessions=[
                session_record("s1", recorded_at="2026-12-03T00:00:00+00:00", cost_usd=1.0),
                session_record("s2", recorded_at="2026-11-01T00:00:00+00:00", cost_usd=5.0),
            ],
        )
        start, end = "2026-12-01T00:00:00+00:00", "2026-12-05T00:00:00+00:00"
        with readonly(self.db) as conn:
            self.assertEqual(merges_between(conn, start, end), 2)
            tokens, cost = cost_between(conn, start, end)
        self.assertEqual((tokens.total, cost), (100, 1.0))

    def test_merge_sem_contar_duas_vezes(self) -> None:
        merged = PullRecord("m1", "https://github.com/o/r/pull/1", "merged")
        seed(
            self.db,
            issues=[issue_snapshot("m1", "PER-1", now="2026-12-03T00:00:00+00:00", pull=merged)],
            merges=[("m1", "PER-1", "2026-12-03T00:00:00+00:00")],
        )
        with readonly(self.db) as conn:
            self.assertEqual(merges_between(conn, "2026-12-01T00:00:00Z", "2026-12-05T00:00:00Z"), 1)

    def test_custo_sem_sessoes_e_null(self) -> None:
        with readonly(self.db) as conn:
            self.assertEqual(cost_between(conn, "a", "b"), (TokenCounts(), None))


class EventReadsTest(ReadTestCase):
    def test_open_questions_e_last_event(self) -> None:
        seed(
            self.db,
            events=[
                question_event("q1", files=("a.py",)),
                question_event("q2", workflow_id="plan-issue-abc", created_at="2026-12-05T09:00:00+00:00"),
                question_event(
                    "a2", kind=EventKind.ANSWER.value, question_key="q2",
                    created_at="2026-12-05T09:30:00+00:00",
                ),
                question_event("f1", kind=EventKind.FAILURE.value, workflow_id="review-issue-abc",
                               created_at="2026-12-05T08:00:00+00:00", text="velha"),
                question_event("f2", kind=EventKind.FAILURE.value, workflow_id="review-issue-abc",
                               created_at="2026-12-05T11:00:00+00:00", text="nova"),
            ],
        )
        with readonly(self.db) as conn:
            questions = open_questions(conn)
            failure = last_event(conn, "failure")["abc"]
        self.assertEqual([q["key"] for q in questions], ["q1"])
        self.assertEqual(questions[0]["files"], ["a.py"])
        self.assertEqual(failure["text"], "nova")

    def test_open_question_count(self) -> None:
        seed(
            self.db,
            events=[
                question_event("q1"),
                question_event("q2", created_at="2026-12-05T09:00:00+00:00"),
                question_event("a9", kind=EventKind.ANSWER.value, question_key="qx"),
            ],
        )
        with readonly(self.db) as conn:
            self.assertEqual(open_question_count(conn), 2)
        self.assertEqual(open_question_count(None), 0)

    def test_last_tests_e_activity_times(self) -> None:
        seed(
            self.db,
            tests=[
                test_run("t1", started_at="2026-12-05T10:00:00+00:00", finished_at="2026-12-05T10:05:00+00:00"),
                test_run("t2", started_at="2026-12-05T11:00:00+00:00", finished_at="2026-12-05T11:30:00+00:00"),
            ],
            logs=[session_log("l1", started_at="2026-12-05T09:00:00+00:00",
                              finished_at="2026-12-05T11:10:00+00:00")],
        )
        with readonly(self.db) as conn:
            self.assertEqual(last_tests(conn)["abc"]["key"], "t2")
            self.assertEqual(activity_times(conn)["abc"], "2026-12-05T11:30:00+00:00")


class LinearWorkspaceUrlTest(ReadTestCase):
    def test_linear_workspace_url(self) -> None:
        seed(self.db, issues=[issue_snapshot()])
        with readonly(self.db) as conn:
            self.assertEqual(linear_workspace_url(conn), "https://linear.app/x")

    def test_linear_workspace_url_mais_recente(self) -> None:
        old = issue_snapshot("a", "PER-1", now="2026-12-01T09:00:00+00:00")
        new = issue_snapshot("b", "PER-2", now="2026-12-05T09:00:00+00:00")
        old = dataclasses.replace(old, snapshot=dataclasses.replace(
            old.snapshot, url="https://linear.app/a/issue/PER-1"))
        new = dataclasses.replace(new, snapshot=dataclasses.replace(
            new.snapshot, url="https://linear.app/b/issue/PER-2"))
        seed(self.db, issues=[new, old])
        with readonly(self.db) as conn:
            self.assertEqual(linear_workspace_url(conn), "https://linear.app/b")

    def test_linear_workspace_url_fallbacks(self) -> None:
        with readonly(self.db) as conn:
            self.assertIsNone(linear_workspace_url(conn))
        self.assertIsNone(linear_workspace_url(None))
        store = MetadataStore(self.db)
        store.upsert_project(
            ProjectSnapshot("p1", "Proj", "PER", None, "https://linear.app/w/project/p1"),
            None, (), "2026-12-05T09:00:00+00:00",
        )
        with readonly(self.db) as conn:
            self.assertEqual(linear_workspace_url(conn), "https://linear.app/w")
        store.upsert_project(
            ProjectSnapshot("p1", "Proj", "PER", None, "https://example.com/x"),
            None, (), "2026-12-05T10:00:00+00:00",
        )
        with readonly(self.db) as conn:
            self.assertIsNone(linear_workspace_url(conn))

    def test_linear_workspace_url_issue_fora_do_padrao(self) -> None:
        item = issue_snapshot(project=ProjectSnapshot(
            "p1", "Proj", "PER", None, "https://linear.app/w/project/p1"))
        item = dataclasses.replace(item, snapshot=dataclasses.replace(
            item.snapshot, url="https://example.com/issue/PER-1"))
        seed(self.db, issues=[item])
        with readonly(self.db) as conn:
            self.assertEqual(linear_workspace_url(conn), "https://linear.app/w")


class NodeReadsTest(ReadTestCase):
    def test_session_nodes_une_tabelas(self) -> None:
        seed(
            self.db,
            sessions=[
                session_record("antiga", recorded_at="2026-12-05T08:00:00+00:00", kind=None),
                session_record("ambas", recorded_at="2026-12-05T09:30:00+00:00", cost_usd=0.2),
                session_record("outra", "zzz"),
            ],
            logs=[
                session_log("ambas", started_at="2026-12-05T09:00:00+00:00", log_path="/l/a.jsonl",
                            round=2, kind="implement_fix", activity="implement_fix"),
                session_log("viva", started_at="2026-12-05T10:00:00+00:00", finished_at=None),
            ],
        )
        with readonly(self.db) as conn:
            nodes = {n["key"]: n for n in session_nodes(conn, "abc")}
        self.assertEqual(list(nodes), ["antiga", "ambas", "viva"])
        self.assertEqual((nodes["antiga"]["has_log"], nodes["antiga"]["status"]), (False, "completed"))
        self.assertEqual(nodes["antiga"]["started_at"], "2026-12-05T08:00:00+00:00")
        self.assertEqual(nodes["ambas"]["started_at"], "2026-12-05T09:00:00+00:00")
        self.assertEqual((nodes["ambas"]["kind"], nodes["ambas"]["round"]), ("implement_fix", 2))
        self.assertEqual(nodes["ambas"]["tokens"], TokenCounts(10, 20, 30, 40))
        self.assertEqual(nodes["ambas"]["cost_usd"], 0.2)
        self.assertTrue(nodes["ambas"]["has_log"])
        self.assertEqual(nodes["viva"]["status"], "running")
        self.assertIsNone(nodes["viva"]["tokens"])
        self.assertEqual(nodes["viva"]["workflow_id"], "implement-issue-abc")
        self.assertNotIn("log_path", nodes["ambas"])

    def test_session_nodes_banco_antigo_sem_logs(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        with readonly(self.db) as conn:
            (node,) = session_nodes(conn, "abc")
        self.assertEqual((node["kind"], node["round"], node["provider"]), (None, None, "claude"))

    def test_test_nodes(self) -> None:
        seed(self.db, tests=[test_run("t1", log_path="/l/t.log"), test_run("t2", "zzz")])
        with readonly(self.db) as conn:
            (node,) = test_nodes(conn, "abc")
        self.assertEqual(node["key"], "t1")
        self.assertEqual(node["kind"], "run_tests")
        self.assertEqual((node["exit_code"], node["failing_count"]), (1, 2))
        self.assertEqual(node["status"], "failed")
        self.assertTrue(node["has_log"])
        with readonly(self.db + "x") as conn:
            self.assertEqual(test_nodes(conn, "abc"), [])


class FailoverEJanelasTest(ReadTestCase):
    def _seed(self) -> None:
        windows = (WindowSample(5000, 0.1, 0.2), WindowSample(9000, 0.0, 0.05))
        seed(
            self.db,
            sessions=[
                session_record("s1", provider="codex", failover_from="claude", windows=windows),
                session_record("s2", recorded_at="2026-12-05T11:00:00+00:00"),
            ],
            logs=[session_log("s1")],
            tests=[test_run("t1", round=2), test_run("t0")],
        )

    def test_session_nodes_failover_e_janelas(self) -> None:
        self._seed()
        with readonly(self.db) as conn:
            nodes = {n["key"]: n for n in session_nodes(conn, "abc")}
        self.assertEqual(nodes["s1"]["failover_from"], "claude")
        self.assertEqual(nodes["s1"]["window_provider"], "codex")
        self.assertEqual(
            sorted(nodes["s1"]["windows"], key=lambda w: w.resets_at),
            [WindowSample(5000, 0.1, 0.2), WindowSample(9000, 0.0, 0.05)],
        )
        self.assertEqual(
            (nodes["s2"]["failover_from"], nodes["s2"]["windows"], nodes["s2"]["window_provider"]),
            (None, [], None),
        )

    def test_session_windows(self) -> None:
        self._seed()
        with readonly(self.db) as conn:
            result = session_windows(conn, ["s1", "s2", "nada"])
            self.assertEqual(session_windows(conn, []), {})
        self.assertEqual(set(result), {"s1"})
        self.assertEqual(result["s1"][0], "codex")
        with readonly(self.db + "x") as conn:
            self.assertEqual(session_windows(conn, ["s1"]), {})

    def test_test_nodes_command_e_round(self) -> None:
        self._seed()
        with readonly(self.db) as conn:
            nodes = {n["key"]: n for n in test_nodes(conn, "abc")}
        self.assertEqual((nodes["t1"]["command"], nodes["t1"]["round"]), ("make test", 2))
        self.assertIsNone(nodes["t0"]["round"])

    def test_session_header_failover_e_janelas(self) -> None:
        self._seed()
        with readonly(self.db) as conn:
            ai = session_header(conn, "s1")
            test = session_header(conn, "t1")
            sem_log = session_header(conn, "s2")
        self.assertEqual(ai["failover_from"], "claude")
        self.assertEqual(ai["window_provider"], "codex")
        self.assertEqual(len(ai["windows"]), 2)
        self.assertEqual(test["round"], 2)
        self.assertEqual((test["failover_from"], test["windows"], test["window_provider"]), (None, [], None))
        self.assertEqual((sem_log["failover_from"], sem_log["windows"]), (None, []))

    def test_banco_sem_colunas_novas(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE sessions(
                    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
                    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
                    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
                    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL);
                CREATE TABLE session_windows(
                    session_key TEXT, resets_at INTEGER, util_first REAL, util_last REAL,
                    PRIMARY KEY (session_key, resets_at));
                CREATE TABLE test_runs(
                    key TEXT PRIMARY KEY, issue_id TEXT, stage TEXT, workflow_id TEXT, run_id TEXT,
                    activity TEXT, command TEXT, started_at TEXT, finished_at TEXT, status TEXT,
                    exit_code INTEGER, failing_count INTEGER, failure_summary TEXT, log_path TEXT);
                INSERT INTO sessions VALUES ('s1', 'abc', 'implement', 'w', 'r1', 'a', 1,
                    '2026-12-05T10:00:00+00:00', 'm', 1, 1, 2, 3, 4, 0.5);
                INSERT INTO session_windows VALUES ('s1', 5000, 0.1, 0.2);
                INSERT INTO test_runs VALUES ('t1', 'abc', 'implement', 'w', 'r1', 'run_tests',
                    'make test', '2026-12-05T10:00:00+00:00', NULL, 'running', NULL, NULL, NULL, NULL);
                """
            )
        with readonly(self.db) as conn:
            (node,) = session_nodes(conn, "abc")
            (test,) = test_nodes(conn, "abc")
            header = session_header(conn, "s1")
            result = session_windows(conn, ["s1"])
        self.assertEqual((node["failover_from"], node["window_provider"]), (None, "claude"))
        self.assertEqual(node["windows"], [WindowSample(5000, 0.1, 0.2)])
        self.assertEqual((test["command"], test["round"]), ("make test", None))
        self.assertEqual((header["failover_from"], header["window_provider"]), (None, "claude"))
        self.assertEqual(result["s1"][0], "claude")


class SessionHeaderTest(ReadTestCase):
    def test_session_header_ia_e_teste(self) -> None:
        seed(
            self.db,
            sessions=[session_record("s1", cost_usd=0.3)],
            logs=[session_log("s1", log_path="/l/s1.jsonl", raw_path="/l/s1.raw.jsonl",
                              skills=("tdd",), outputs=("plan.md",), round=2, kind="implement_fix")],
            tests=[test_run("t1", log_path="/l/t1.log")],
        )
        with readonly(self.db) as conn:
            ai = session_header(conn, "s1")
            test = session_header(conn, "t1")
            self.assertIsNone(session_header(conn, "nada"))
        self.assertEqual((ai["kind"], ai["round"], ai["status"]), ("implement_fix", 2, "completed"))
        self.assertEqual((ai["skills"], ai["outputs"]), (["tdd"], ["plan.md"]))
        self.assertEqual(ai["tokens"], TokenCounts(10, 20, 30, 40))
        self.assertEqual(ai["cost_usd"], 0.3)
        self.assertEqual(ai["log_path"], "/l/s1.jsonl")
        self.assertEqual((ai["issue_id"], ai["stage"], ai["provider"]), ("abc", "implement", "claude"))
        self.assertEqual((test["kind"], test["command"], test["exit_code"]), ("run_tests", "make test", 1))
        self.assertEqual((test["failing_count"], test["failure_summary"]), (2, "2 testes falharam"))
        self.assertIsNone(test["tokens"])
        self.assertEqual(test["log_path"], "/l/t1.log")

    def test_session_header_nao_le_raw(self) -> None:
        seed(self.db, logs=[session_log("s1", raw_path="/l/raw")])
        with readonly(self.db) as conn:
            self.assertNotIn("raw_path", session_header(conn, "s1"))

    def test_session_header_so_em_sessions(self) -> None:
        seed(self.db, sessions=[session_record("antiga", kind="implement")])
        with readonly(self.db) as conn:
            header = session_header(conn, "antiga")
        self.assertEqual((header["status"], header["log_path"], header["kind"]), ("completed", None, "implement"))

    def test_session_header_sem_banco(self) -> None:
        with readonly(self.db) as conn:
            self.assertIsNone(session_header(conn, "s1"))



class AuthKindReadsTest(ReadTestCase):
    def test_auth_kind_no_no_e_no_header(self) -> None:
        seed(
            self.db,
            sessions=[
                dataclasses.replace(session_record("s1"), auth_kind="api_key"),
                dataclasses.replace(session_record("s2"), auth_kind="subscription"),
                session_record("s3"),
            ],
            logs=[
                session_log("s1", log_path="/l/s1.jsonl"),
                session_log("viva", started_at="2026-12-05T11:00:00+00:00", finished_at=None),
            ],
        )
        with readonly(self.db) as conn:
            nodes = {n["key"]: n for n in session_nodes(conn, "abc")}
            self.assertEqual(session_header(conn, "s1")["auth_kind"], "api_key")  # ramo session_logs
            self.assertEqual(session_header(conn, "s2")["auth_kind"], "subscription")  # só sessions
            self.assertIsNone(session_header(conn, "viva")["auth_kind"])  # ainda rodando
        self.assertEqual(
            {k: n["auth_kind"] for k, n in nodes.items()},
            {"s1": "api_key", "s2": "subscription", "s3": None, "viva": None},
        )

    def test_auth_kind_banco_sem_coluna(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        with readonly(self.db) as conn:
            (node,) = session_nodes(conn, "abc")
            self.assertIsNone(node["auth_kind"])
            self.assertIsNone(session_header(conn, "s1")["auth_kind"])


OLD_DDL = """
CREATE TABLE sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL,
    provider TEXT NOT NULL DEFAULT 'claude', failover_from TEXT);
CREATE TABLE session_windows(
    session_key TEXT, resets_at INTEGER, util_first REAL, util_last REAL,
    provider TEXT NOT NULL DEFAULT 'claude', PRIMARY KEY (session_key, resets_at));
INSERT INTO sessions VALUES ('s1', 'abc', 'implement', 'implement-issue-abc', 'r1', 'implement_fix',
    1, '2026-12-05T10:00:00+00:00', 'm', 1, 1, 2, 3, 4, 0.5, 'claude', NULL);
"""


class OldDatabaseTest(ReadTestCase):
    def test_banco_antigo(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        with readonly(self.db) as conn:
            self.assertEqual(set(load_issues(conn)), {"abc"})
            self.assertEqual(find_issue(conn, "abc").issue_id, "abc")
            self.assertEqual(search_issues(conn, "abc"), [])
            row = load_usage(conn)["abc"]
            self.assertEqual((row.fix_attempts, row.rounds), (1, {}))
            self.assertEqual(open_questions(conn), [])
            self.assertEqual(last_event(conn, "failure"), {})
            self.assertEqual(last_tests(conn), {})
            self.assertEqual(activity_times(conn), {})
            self.assertEqual(merges_between(conn, "2026-12-01", "2026-12-06"), 0)
            self.assertEqual(cost_between(conn, "2026-12-01T00:00:00Z", "2026-12-06T00:00:00Z")[1], 0.5)

    def test_sem_banco(self) -> None:
        with readonly(self.db) as conn:
            self.assertEqual(load_issues(conn), {})
            self.assertEqual(load_usage(conn), {})
            self.assertEqual(open_questions(conn), [])
            self.assertEqual(merges_between(conn, "a", "b"), 0)


if __name__ == "__main__":
    unittest.main()
