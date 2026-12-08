import unittest
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.issue_view import StageExecution, derive_issue_view
from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.orchestration.sessions import MAX_FIX_ATTEMPTS
from software_factory.orchestration.token_usage import (
    IssueUsage,
    StageUsage,
    TokenCounts,
    WindowSample,
    session_share,
)
from software_factory.ui.assemble import (
    IssueItem,
    active_between,
    needs_you_json,
    build_items,
    detail_cards,
    expanded_json,
    paginate,
    parse_period,
    row_json,
    run_tree,
    select,
    sort_items,
    type_options,
    window_json,
)
from software_factory.ui.reads import IssueRow, UsageRow
from software_factory.ui.temporal_reads import IssueRun

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def at(hours_ago: float) -> datetime:
    return NOW - timedelta(hours=hours_ago)


def issue_run(
    issue_id: str,
    stage: str = "implement",
    status: str = "completed",
    start: datetime | None = None,
    close: datetime | None = None,
    run_id: str = "r1",
    **kwargs,
) -> IssueRun:
    start = start or at(3)
    if status != "running" and close is None:
        close = start + timedelta(hours=1)
    kwargs.setdefault("published", True)
    execution = StageExecution(stage=stage, status=status, started_at=start, closed_at=close, **kwargs)
    return IssueRun(issue_id, f"{stage}-issue-{issue_id}", run_id, execution)


def item(
    issue_id: str = "a",
    runs: list[IssueRun] | None = None,
    updated_at: datetime | None = None,
    type: str | None = "feature",
    **issue_fields,
) -> IssueItem:
    runs = runs or []
    view = derive_issue_view([r.execution for r in runs], NOW) if runs else None
    issue = IssueRow(issue_id, issue_fields.pop("identifier", issue_id.upper()), type=type, **issue_fields)
    return IssueItem(issue_id, issue, view, None, runs, updated_at or NOW, None, None, None)


def usage_row(cost: float | None = 1.0, last_at: str | None = None) -> UsageRow:
    stage = StageUsage(TokenCounts(1, 2, 3, 4), cost, ("claude",), (), 1, False)
    return UsageRow(IssueUsage({"implement": stage}, stage), {"claude": 1}, 0, {"implement": 2}, last_at)


class PeriodTest(unittest.TestCase):
    def test_parse_period(self) -> None:
        self.assertEqual(parse_period("today", None, None, NOW), (datetime(2026, 12, 5, tzinfo=UTC), NOW))
        self.assertEqual(parse_period("week", None, None, NOW), (NOW - timedelta(days=7), NOW))
        self.assertEqual(parse_period("14d", None, None, NOW), (NOW - timedelta(days=14), NOW))
        start, end = parse_period("range", "2026-11-01", "2026-11-03", NOW)
        self.assertEqual(start, datetime(2026, 11, 1, tzinfo=UTC))
        self.assertEqual(end, datetime(2026, 11, 3, 23, 59, 59, 999000, tzinfo=UTC))

    def test_parse_period_invalido(self) -> None:
        for args in (("range", "2026-11-01", None), ("range", None, "2026-11-01"),
                     ("month", None, None), ("range", "ontem", "2026-11-01"),
                     ("range", "2026-11-03", "2026-11-01")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                parse_period(*args, NOW)


class BuildItemsTest(unittest.TestCase):
    def test_updated_at_maior_fonte(self) -> None:
        issues = {"a": IssueRow("a", "PER-1", updated_at=at(10).isoformat())}
        cases = {
            "runs": ({"a": [issue_run("a", start=at(8))]}, {}, {}, [], at(7)),
            "usage": ({}, {"a": usage_row(last_at=at(2).isoformat())}, {}, [], at(2)),
            "activity": ({}, {}, {"a": at(1).isoformat()}, [], at(1)),
            "question": ({}, {}, {}, [{"issue_id": "a", "created_at": at(0.5).isoformat()}], at(0.5)),
            "issue": ({}, {}, {}, [], at(10)),
        }
        for name, (runs, usage, activity, questions, expected) in cases.items():
            with self.subTest(name):
                (result,) = build_items(issues, usage, runs, activity, questions, {}, {}, NOW)
                self.assertEqual(result.updated_at, expected)

    def test_une_fontes_e_cria_issue_sem_metadado(self) -> None:
        items = build_items({}, {"u": usage_row()}, {"r": [issue_run("r")]}, {}, [], {}, {}, NOW)
        by_id = {i.issue_id: i for i in items}
        self.assertEqual(set(by_id), {"u", "r"})
        self.assertEqual(by_id["u"].issue.identifier, "u")
        self.assertIsNone(by_id["u"].view)
        self.assertEqual(by_id["r"].view.state, "idle")

    def test_pergunta_falha_e_teste(self) -> None:
        question = {"issue_id": "a", "created_at": at(1).isoformat(), "text": "q"}
        (result,) = build_items(
            {"a": IssueRow("a", "PER-1")}, {}, {}, {}, [question],
            {"a": {"text": "falhou"}}, {"a": {"status": "failed"}}, NOW,
        )  # fmt: skip
        self.assertEqual(result.question["text"], "q")
        self.assertEqual(result.failure["text"], "falhou")
        self.assertEqual(result.last_test["status"], "failed")


class SelectTest(unittest.TestCase):
    def test_select_filtra_estado_tipo_e_periodo(self) -> None:
        running = item("a", [issue_run("a", status="running")], updated_at=at(1))
        failed = item("b", [issue_run("b", outcome="failed")], updated_at=at(2), type="Bug")
        old = item("c", [issue_run("c", status="running")], updated_at=at(24 * 10))
        start, end = NOW - timedelta(days=7), NOW
        self.assertEqual([i.issue_id for i in select([failed, running, old], start, end, None, None)], ["a", "b"])
        self.assertEqual([i.issue_id for i in select([failed, running], start, end, frozenset({"failed"}), None)], ["b"])
        self.assertEqual([i.issue_id for i in select([failed, running], start, end, None, "bug")], ["b"])

    def test_select_sem_view_sai_com_filtro_de_estado(self) -> None:
        orphan = item("a")
        start = NOW - timedelta(days=1)
        self.assertEqual(select([orphan], start, NOW, frozenset({"running"}), None), [])
        self.assertEqual(select([orphan], start, NOW, None, None), [orphan])

    def test_select_inclui_fim_do_periodo(self) -> None:
        self.assertEqual(len(select([item("a", updated_at=NOW)], NOW - timedelta(days=1), NOW, None, None)), 1)

    def test_paginate(self) -> None:
        items = [item(str(n)) for n in range(25)]
        self.assertEqual([i.issue_id for i in paginate(items, 2, 10)], [str(n) for n in range(10, 20)])
        self.assertEqual(paginate(items, 4, 10), [])


class OptionsAndSortTest(unittest.TestCase):
    def test_type_options(self) -> None:
        items = [item("a", type="bug"), item("b", type="feature"), item("c", type="Feature"),
                 item("d", type=None)]
        self.assertEqual(type_options(items), ["bug", "Feature"])

    def test_sort_items_cost(self) -> None:
        cheap = item("a", updated_at=at(1))
        cheap.usage = usage_row(cost=1.0)
        unknown = item("b", updated_at=at(0))
        unknown.usage = usage_row(cost=None)
        pricey_old = item("c", updated_at=at(5))
        pricey_old.usage = usage_row(cost=3.0)
        pricey_new = item("d", updated_at=at(2))
        pricey_new.usage = usage_row(cost=3.0)
        items = [cheap, unknown, pricey_old, pricey_new]
        self.assertEqual([i.issue_id for i in sort_items(items, "cost")], ["d", "c", "a", "b"])
        self.assertEqual([i.issue_id for i in items], ["a", "b", "c", "d"])

    def test_sort_items_updated(self) -> None:
        items = [item("a", updated_at=at(3)), item("b", updated_at=at(1)), item("c", updated_at=at(2))]
        start, end = NOW - timedelta(days=1), NOW
        self.assertEqual(sort_items(items, "updated"), select(items, start, end, None, None))


class RowJsonTest(unittest.TestCase):
    def test_row_sem_view_steps_not_started(self) -> None:
        row = row_json(item("a", identifier="PER-1"), NOW)
        self.assertEqual(row["identifier"], "PER-1")
        self.assertIsNone(row["state"])
        self.assertEqual([s["stage"] for s in row["steps"]], ["plan", "implement", "review", "done"])
        self.assertEqual({s["status"] for s in row["steps"]}, {"not_started"})
        self.assertEqual(row["tokens"]["total"], 0)
        self.assertIsNone(row["tokens"]["cost_usd"])
        self.assertEqual(row["updated_at"], NOW.isoformat())

    def test_row_com_view_e_uso(self) -> None:
        base = item("a", [issue_run("a", status="running", start=at(2), attempt=2)], project_id="p1",
                    project_name="Proj")
        base.usage = usage_row(cost=1.5)
        row = row_json(base, NOW)
        self.assertEqual((row["state"], row["stage"]), ("running", "implement"))
        self.assertEqual(row["project"], {"id": "p1", "name": "Proj"})
        implement = row["steps"][1]
        self.assertEqual(implement["status"], "running")
        self.assertEqual(implement["duration_s"], 7200.0)
        self.assertEqual((implement["attempt"], implement["attempt_limit"]), (2, MAX_FIX_ATTEMPTS))
        self.assertEqual(row["tokens"]["cost_usd"], 1.5)


class RowAttemptTest(unittest.TestCase):
    def attempt(self, stage: str, attempt: int | None) -> tuple:
        row = row_json(item("a", [issue_run("a", stage, status="running", start=at(2), attempt=attempt)]), NOW)
        return row["attempt"], row["attempt_limit"]

    def test_row_attempt_no_topo(self) -> None:
        self.assertEqual(self.attempt("implement", 2), (2, MAX_FIX_ATTEMPTS))
        self.assertEqual(self.attempt("implement", 0), (None, None))
        self.assertEqual(self.attempt("implement", None), (None, None))
        self.assertEqual(self.attempt("plan", 1), (None, None))
        self.assertEqual(self.attempt("review", 1), (1, MAX_REVIEW_ROUNDS))

    def test_row_sem_view_sem_attempt(self) -> None:
        row = row_json(item("a"), NOW)
        self.assertEqual((row["attempt"], row["attempt_limit"]), (None, None))


class ExpandedJsonTest(unittest.TestCase):
    def test_links_branch(self) -> None:
        full = item("a", repo="acme/app", branch="factory/PER-1")
        self.assertEqual(
            expanded_json(full, "u", "n", NOW)["links"]["branch"],
            "https://github.com/acme/app/tree/factory/PER-1",
        )
        self.assertIsNone(expanded_json(item("b", repo="acme/app"), "u", "n", NOW)["links"]["branch"])
        self.assertIsNone(expanded_json(item("c", branch="x"), "u", "n", NOW)["links"]["branch"])

    def test_retry_hint_por_etapa(self) -> None:
        for stage, text in [
            ("plan", "Move the issue back to To Do to retry."),
            ("implement", "Move the issue back to In Progress to retry."),
            ("review", "Move the issue back to In Review to retry."),
        ]:
            with self.subTest(stage=stage):
                failed = item("a", [issue_run("a", stage, outcome="failed")])
                self.assertEqual(expanded_json(failed, "u", "n", NOW)["status_block"]["retry_hint"], text)

    def test_retry_hint_etapa_desconhecida(self) -> None:
        failed = item("a", [issue_run("a", "plan", status="timed_out", published=False)])
        block = expanded_json(failed, "u", "n", NOW)["status_block"]
        self.assertEqual(block["retry_hint"], "Check the run in Temporal before retrying.")
        self.assertEqual(block["hint"], {"action": "retry", "move_to": None})

    def test_retry_hint_null_sem_falha(self) -> None:
        merged = item("a", [issue_run("a", "review", outcome="merged")])
        self.assertIsNone(expanded_json(merged, "u", "n", NOW)["status_block"]["retry_hint"])
        running = item("b", [issue_run("b", status="running")])
        self.assertIsNone(expanded_json(running, "u", "n", NOW)["status_block"]["retry_hint"])

    def test_links_compare_so_com_repo_e_branch(self) -> None:
        full = item("a", url="https://linear/PER-1", repo="o/r", default_branch="main", branch="factory/PER-1")
        links = expanded_json(full, "http://ui", "ns", NOW)["links"]
        self.assertEqual(links["compare"], "https://github.com/o/r/compare/main...factory/PER-1")
        self.assertEqual(links["linear"], "https://linear/PER-1")
        self.assertIsNone(expanded_json(item("b", repo="o/r"), "http://ui", "ns", NOW)["links"]["compare"])

    def test_link_temporal_run_mais_recente(self) -> None:
        runs = [issue_run("a", "plan", start=at(5)), issue_run("a", "review", start=at(1))]
        links = expanded_json(item("a", runs), "http://ui", "ns", NOW)["links"]
        self.assertEqual(links["temporal"], "http://ui/namespaces/ns/workflows/review-issue-a")
        self.assertIsNone(expanded_json(item("b"), "http://ui", "ns", NOW)["links"]["temporal"])

    def test_activity_so_rodando(self) -> None:
        failed = item("a", [issue_run("a", outcome="failed", activity="run_tests")])
        block = expanded_json(failed, "http://ui", "ns", NOW)["status_block"]
        self.assertIsNone(block["activity"])
        self.assertEqual(block["hint"], {"action": "retry", "move_to": "In Progress"})
        running = item("b", [issue_run("b", status="running", activity="run_tests")])
        self.assertEqual(expanded_json(running, "http://ui", "ns", NOW)["status_block"]["activity"], "run_tests")

    def test_estagios_pergunta_teste_e_pr(self) -> None:
        base = item("a", pr_number=7, pr_url="https://github.com/o/r/pull/7", pr_state="open", branch="b")
        base.usage = usage_row()
        base.question = {"text": "q", "reason": "decision", "created_at": "t", "expires_at": None,
                         "comment_id": "c1", "issue_id": "a"}
        base.failure = {"text": "f", "created_at": "t2"}
        base.last_test = {"status": "failed", "failing_count": 2, "failure_summary": "s",
                          "finished_at": "t3", "key": "k"}
        data = expanded_json(base, "http://ui", "ns", NOW)
        self.assertEqual(data["stages"]["implement"]["round"], 2)
        self.assertEqual(data["stages"]["implement"]["tokens"]["total"], 10)
        self.assertEqual(data["stages"]["plan"]["tokens"]["total"], 0)
        self.assertEqual(data["question"], {
            "text": "q", "reason": "decision", "reason_text": "The analysis needs a decision",
            "created_at": "t", "expires_at": None, "expires_soon": False, "comment_id": "c1",
            "merge_approval": False, "files": [], "sha": None, "sha_short": None, "answerable": False,
        })
        self.assertEqual(data["failure"], {"text": "f", "created_at": "t2"})
        self.assertEqual(data["last_test"], {"status": "failed", "failing_count": 2,
                                             "failure_summary": "s", "finished_at": "t3"})
        self.assertEqual(data["pr"], {"number": 7, "url": "https://github.com/o/r/pull/7", "state": "open"})
        self.assertEqual(data["links"]["pr"], "https://github.com/o/r/pull/7")
        self.assertEqual(data["branch"], "b")
        self.assertIsNone(expanded_json(item("x"), "u", "n", NOW)["status_block"])
        self.assertIsNone(expanded_json(item("x"), "u", "n", NOW)["pr"])


class OverviewPiecesTest(unittest.TestCase):
    def test_active_between(self) -> None:
        start, end = at(24), at(0)
        runs = {
            "antes": [issue_run("antes", start=at(50), close=at(30))],
            "rodando": [issue_run("rodando", status="running", start=at(100))],
            "fechou_dentro": [issue_run("fechou_dentro", start=at(30), close=at(10))],
            "depois": [issue_run("depois", start=at(-1), close=at(-2))],
        }
        self.assertEqual(active_between(runs, start, end), 2)

    def test_needs_you_merge_approval_e_etapa(self) -> None:
        questions = [
            {"issue_id": "x", "workflow_id": "review-issue-x", "reason": "sensitive_merge", "text": "merge?",
             "created_at": "t1", "expires_at": "t9", "files": ["a.py"], "comment_id": "c1"},
            {"issue_id": "y", "workflow_id": "plan-issue-y", "reason": "decision", "text": "?",
             "created_at": "t2", "expires_at": None, "files": [], "comment_id": None},
        ]
        result = needs_you_json(questions, {"x": IssueRow("x", "PER-9", title="Nove")}, {}, NOW)
        self.assertEqual(result[0], {
            "identifier": "PER-9", "issue_id": "x", "title": "Nove", "reason": "sensitive_merge",
            "reason_text": "Approve merge: changes a.py", "text": "merge?", "stage": "review",
            "waiting_since": "t1", "created_at": "t1", "expires_at": "t9", "expires_soon": False,
            "merge_approval": True, "files": ["a.py"], "comment_id": "c1", "sha": None,
            "sha_short": None, "answerable": False,
        })
        self.assertEqual((result[1]["identifier"], result[1]["stage"], result[1]["merge_approval"]),
                         ("y", "plan", False))



def merge_question(run_id: str = "r1", **extra) -> dict:
    question = {
        "issue_id": "a", "workflow_id": "review-issue-a", "run_id": run_id,
        "reason": "sensitive_merge", "text": "?", "created_at": "t",
        "expires_at": (NOW + timedelta(hours=5)).isoformat(), "comment_id": "c1",
        "files": ["CLAUDE.md"], "sha": "a1b2c3d4e5f6",
    }
    question.update(extra)
    return question


class QuestionJsonTest(unittest.TestCase):
    def with_question(self, question: dict, runs: list[IssueRun]) -> IssueItem:
        result = item("a", runs, default_branch="main")
        result.question = question
        return result

    def test_pergunta_merge_sensivel_com_sha(self) -> None:
        runs = [issue_run("a", "review", status="running", run_id="r1", waiting=True)]
        question = merge_question()
        expanded = expanded_json(self.with_question(question, runs), "u", "n", NOW)["question"]
        needs = needs_you_json([question], {}, {"a": runs}, NOW)[0]
        for data in (expanded, needs):
            with self.subTest(keys=sorted(data)):
                self.assertEqual(data["sha"], "a1b2c3d4e5f6")
                self.assertEqual(data["sha_short"], "a1b2c3d")
                self.assertEqual(data["files"], ["CLAUDE.md"])
                self.assertIs(data["merge_approval"], True)
                self.assertEqual(data["reason_text"], "Approve merge: changes CLAUDE.md")
                self.assertIs(data["expires_soon"], True)
                self.assertIs(data["answerable"], True)

    def test_pergunta_orfa_nao_responde(self) -> None:
        # Review Focus 1: a pergunta é do run r0, que já fechou; quem roda é o r1.
        runs = [
            issue_run("a", "review", run_id="r0", start=at(5)),
            issue_run("a", "review", status="running", run_id="r1"),
        ]
        question = merge_question(run_id="r0")
        expanded = expanded_json(self.with_question(question, runs), "u", "n", NOW)["question"]
        self.assertIs(expanded["answerable"], False)
        self.assertIs(needs_you_json([question], {}, {"a": runs}, NOW)[0]["answerable"], False)
        self.assertIs(needs_you_json([question], {}, {}, NOW)[0]["answerable"], False)

    def test_expires_soon(self) -> None:
        for expires_at, expected in [
            ((NOW + timedelta(hours=25)).isoformat(), False),
            ((NOW - timedelta(hours=1)).isoformat(), True),
            (None, False),
        ]:
            with self.subTest(expires_at=expires_at):
                data = needs_you_json([merge_question(expires_at=expires_at)], {}, {}, NOW)[0]
                self.assertIs(data["expires_soon"], expected)

    def test_sem_sha(self) -> None:
        # Review Focus 4
        question = merge_question(files=[])
        del question["sha"]
        data = needs_you_json([question], {}, {}, NOW)[0]
        self.assertIsNone(data["sha"])
        self.assertIsNone(data["sha_short"])
        self.assertEqual(data["reason_text"], "Approve merge: changes sensitive files")


class StatusBlockTextsTest(unittest.TestCase):
    def block(self, value: IssueItem) -> dict:
        return expanded_json(value, "u", "n", NOW)["status_block"]

    def test_status_block_textos(self) -> None:
        running = item("a", [issue_run("a", status="running", activity="implement_plan")])
        running.running_provider = "codex"
        self.assertEqual(
            self.block(running)["activity_text"], "Codex is implementing the plan (implement_plan)."
        )
        merged = item(
            "b", [issue_run("b", "review", outcome="merged")],
            default_branch="main", pr_merge_method="squash", pr_number=142,
        )
        self.assertEqual(self.block(merged)["outcome_text"], "Squash merged into main · PR #142.")
        paused = item("c", [issue_run("c", "plan", outcome="paused")])
        self.assertEqual(
            self.block(paused)["resume_hint"], "Move it back to To Do to resume from the last checkpoint."
        )
        queued = item("d", [issue_run("d", "plan", outcome="blocked")], blocked_by=("ATL-131",))
        block = self.block(queued)
        self.assertEqual(block["blocked_by"], ["ATL-131"])
        self.assertEqual(block["outcome_text"], "Waiting for ATL-131 to be done.")
        self.assertEqual(block["resume_hint"], "Planning starts automatically when it is.")
        busy = item("e", [issue_run("e", status="running", activity="x")], blocked_by=("X",))
        self.assertEqual(self.block(busy)["blocked_by"], [])

    def test_steps_com_inicio_e_fim(self) -> None:
        first = row_json(item("a", [issue_run("a", "plan", start=at(5), close=at(4))]), NOW)["steps"][0]
        self.assertEqual(first["started_at"], at(5).isoformat())
        self.assertEqual(first["finished_at"], at(4).isoformat())
        for step in row_json(item("b"), NOW)["steps"]:
            self.assertEqual((step["started_at"], step["finished_at"]), (None, None))

    def test_build_items_provedor_em_andamento(self) -> None:
        runs = {"a": [issue_run("a", status="running")]}
        built = build_items({}, {}, runs, {}, [], {}, {}, NOW, running={"a": "claude"})
        self.assertEqual(built[0].running_provider, "claude")
        self.assertIsNone(build_items({}, {}, runs, {}, [], {}, {}, NOW)[0].running_provider)


def node(key: str, run_id: str = "r1", stage: str = "implement", start: datetime | None = None, **extra) -> dict:
    data = {
        "key": key, "stage": stage, "workflow_id": f"{stage}-issue-a", "run_id": run_id,
        "activity": "implement_issue", "kind": "implement", "round": None, "provider": "claude",
        "model": "m", "started_at": (start or at(2)).isoformat(),
        "finished_at": ((start or at(2)) + timedelta(minutes=10)).isoformat(), "status": "completed",
        "error": None, "tokens": TokenCounts(1, 1, 1, 1), "cost_usd": 0.1, "has_log": True,
    }
    data.update(extra)
    return data


def test_node(key: str, run_id: str = "r1", start: datetime | None = None, **extra) -> dict:
    begin = start or at(1)
    data = {
        "key": key, "stage": "implement", "workflow_id": "implement-issue-a", "run_id": run_id,
        "activity": "run_tests", "kind": "run_tests", "started_at": begin.isoformat(),
        "finished_at": (begin + timedelta(minutes=5)).isoformat(), "status": "passed", "exit_code": 0,
        "failing_count": 0, "failure_summary": None, "has_log": False, "command": None, "round": None,
    }
    data.update(extra)
    return data


test_node.__test__ = False


class RunTreeTest(unittest.TestCase):
    def test_duracao_da_tentativa_soma_os_runs(self) -> None:
        sessions = [node("a", run_id="r1", start=at(50)), node("b", run_id="r2", start=at(2))]
        tests = [
            test_node("ta", run_id="r1", start=at(50) + timedelta(minutes=10)),
            test_node("tb", run_id="r2", start=at(2) + timedelta(minutes=10)),
        ]
        (attempt,) = run_tree([], sessions, tests, NOW)[0]["attempts"]
        self.assertEqual(attempt["round"], 0)
        # Cada run: sessão (10 min) + teste (5 min) = 15 min; o intervalo ocioso fica fora.
        self.assertEqual(attempt["duration_s"], 2 * 15 * 60.0)
    def test_no_de_sessao_expoe_auth_kind(self) -> None:
        tests = [test_node("t1", start=at(1), status="failed", exit_code=1)]
        tree = run_tree([], [node("s1", auth_kind="api_key"), node("s2", start=at(1.5))], tests, NOW)
        by_key = {s["key"]: s for a in tree[0]["attempts"] for s in a["sessions"]}
        self.assertEqual(by_key["s1"]["auth_kind"], "api_key")
        self.assertIsNone(by_key["s2"]["auth_kind"])
        self.assertNotIn("auth_kind", by_key["t1"])
        self.assertNotIn("tokens", by_key["t1"])
        self.assertEqual(by_key["t1"]["exit_code"], 1)

    def test_agrupa_por_round(self) -> None:
        sessions = [
            node("s0", start=at(5)),
            node("a1", start=at(3), round=1, activity="analyze_failure"),
            node("f1", start=at(2.5), round=1, activity="implement_fix"),
        ]
        tests = [test_node("t0", start=at(4), status="failed"), test_node("t1", start=at(2), round=1, status="failed")]
        tree = run_tree([], sessions, tests, NOW)
        (stage,) = tree
        self.assertEqual(stage["stage"], "implement")
        self.assertEqual(stage["attempt_limit"], MAX_FIX_ATTEMPTS)
        self.assertEqual(stage["attempt_limit"], 5)
        attempts = stage["attempts"]
        self.assertEqual([a["round"] for a in attempts], [0, 1])
        self.assertEqual([s["key"] for s in attempts[0]["sessions"]], ["s0", "t0"])
        self.assertEqual([s["key"] for s in attempts[1]["sessions"]], ["a1", "f1", "t1"])
        self.assertEqual(attempts[1]["status"], "failed")
        self.assertEqual(attempts[1]["started_at"], at(3).isoformat())

    def test_limite_por_etapa(self) -> None:
        tree = run_tree([], [node("p", stage="plan", start=at(9)), node("r", stage="review", start=at(1))], [], NOW)
        self.assertEqual([(s["stage"], s["attempt_limit"]) for s in tree], [("plan", None), ("review", MAX_REVIEW_ROUNDS)])

    def test_teste_sem_round_herda_sessao_anterior(self) -> None:
        sessions = [node("f1", start=at(3), round=1), node("f2", start=at(1), round=2)]
        tests = [test_node("t", start=at(2))]
        attempts = run_tree([], sessions, tests, NOW)[0]["attempts"]
        self.assertEqual([(a["round"], [s["key"] for s in a["sessions"]]) for a in attempts],
                         [(1, ["f1", "t"]), (2, ["f2"])])

    def test_teste_sem_round_e_sem_sessao_anterior_vai_para_zero(self) -> None:
        sessions = [node("f1", start=at(1), round=1), node("x", "r2", start=at(5), round=3)]
        attempts = run_tree([], sessions, [test_node("t", start=at(2))], NOW)[0]["attempts"]
        self.assertEqual([(a["round"], [s["key"] for s in a["sessions"]]) for a in attempts],
                         [(0, ["t"]), (1, ["f1"]), (3, ["x"])])

    def test_status_da_tentativa(self) -> None:
        sessions = [
            node("s0", start=at(5)),
            node("f1", start=at(3), round=1, finished_at=None, status="running", tokens=None),
            node("f2", start=at(2), round=2, status="failed"),
        ]
        tests = [test_node("t0", start=at(4), status="passed")]
        attempts = run_tree([], sessions, tests, NOW)[0]["attempts"]
        self.assertEqual([a["status"] for a in attempts], ["passed", "running", "failed"])

    def test_totais_da_tentativa_e_da_etapa(self) -> None:
        sessions = [
            node("s0", start=at(5), tokens=TokenCounts(1, 2, 3, 4), cost_usd=0.5),
            node("f1", start=at(3), round=1, tokens=TokenCounts(10, 0, 0, 0), cost_usd=None),
            node("f2", start=at(2.5), round=1, tokens=TokenCounts(0, 5, 0, 0), cost_usd=0.25),
            node("f3", start=at(2.2), round=1, tokens=None, cost_usd=None),
        ]
        tests = [test_node("t1", start=at(2), round=1)]
        runs = [issue_run("a", "implement", run_id="r1", start=at(6)),
                issue_run("a", "implement", run_id="r2", start=at(3), close=at(2.5))]
        stage = run_tree(runs, sessions, tests, NOW)[0]
        first, second = stage["attempts"]
        self.assertEqual(first["tokens"]["total"], 10)
        self.assertEqual(first["tokens"]["cost_usd"], 0.5)
        self.assertEqual(second["tokens"]["total"], 15)
        self.assertEqual(second["tokens"]["cost_usd"], 0.25)
        # do início de f1 (3h atrás) ao fim de t1 (2h atrás - 5 min)
        self.assertEqual(second["duration_s"], 3600.0 + 300.0)
        self.assertEqual(stage["tokens"]["total"], 25)
        self.assertEqual(stage["tokens"]["cost_usd"], 0.75)
        self.assertEqual(stage["duration_s"], 3600.0 + 1800.0)
        without_run = run_tree([], sessions, tests, NOW)[0]
        self.assertEqual(without_run["duration_s"], first["duration_s"] + second["duration_s"])

    def test_tokens_nulos_sem_no_com_tokens(self) -> None:
        stage = run_tree([], [], [test_node("t1")], NOW)[0]
        self.assertIsNone(stage["tokens"])
        self.assertIsNone(stage["attempts"][0]["tokens"])
        self.assertEqual(stage["attempts"][0]["status"], "passed")

    def test_run_rodando_sem_no(self) -> None:
        tree = run_tree([issue_run("a", "review", status="running", start=at(1))], [], [], NOW)
        (stage,) = tree
        self.assertEqual((stage["stage"], stage["attempts"], stage["duration_s"]), ("review", [], 3600.0))
        self.assertIsNone(stage["tokens"])

    def test_no_traz_failover_janela_e_comando(self) -> None:
        windows = [WindowSample(100, 0.10, 0.12), WindowSample(200, 0.0, 0.03)]
        sessions = [
            node("s1", start=at(3), failover_from="codex", windows=windows, window_provider="claude"),
            node("s2", start=at(2)),
        ]
        tests = [test_node("t1", start=at(1), command="make test")]
        nodes = {s["key"]: s for s in run_tree([], sessions, tests, NOW)[0]["attempts"][0]["sessions"]}
        share = session_share(windows)
        self.assertEqual(
            nodes["s1"]["window"],
            {"provider": "claude", "share": share, "resets_at": datetime.fromtimestamp(200, UTC).isoformat()},
        )
        self.assertEqual(nodes["s1"]["window_text"], "Used 5.0% of Claude's 5-hour window")
        self.assertEqual(nodes["s1"]["failover_from"], "codex")
        self.assertIsNone(nodes["s2"]["window"])
        self.assertIsNone(nodes["s2"]["window_text"])
        self.assertIsNone(nodes["s2"]["failover_from"])
        self.assertEqual(nodes["t1"]["command"], "make test")
        self.assertNotIn("window", nodes["t1"])

    def test_window_json(self) -> None:
        self.assertIsNone(window_json("claude", []))
        self.assertEqual(window_json("codex", [WindowSample(50, 0.2, 0.25)])["provider"], "codex")

    def test_sessao_rodando_dura_ate_agora(self) -> None:
        tree = run_tree([], [node("s1", start=at(1), finished_at=None, status="running", tokens=None)], [], NOW)
        (attempt,) = tree[0]["attempts"]
        session = attempt["sessions"][0]
        self.assertEqual(session["duration_s"], 3600.0)
        self.assertIsNone(session["tokens"])
        self.assertEqual((attempt["status"], attempt["duration_s"]), ("running", 3600.0))


class DetailCardsTest(unittest.TestCase):
    def detail_item(self, tokens: TokenCounts, shares=()) -> IssueItem:
        stage = StageUsage(tokens, 2.0, ("claude",), shares, 3, False)
        base = item("a", [issue_run("a", start=at(5), close=at(1))])
        base.usage = UsageRow(IssueUsage({"implement": stage}, stage), {"claude": 2, "codex": 1}, 2, {}, None)
        return base

    def test_cards_cache_read_pct(self) -> None:
        cards = detail_cards(self.detail_item(TokenCounts(100, 50, 100, 800), (("claude", 0.25),)), [], NOW)
        self.assertEqual(cards["tokens"]["cache_read_pct"], 0.8)
        self.assertEqual(cards["tokens"]["total"], 1050)
        self.assertEqual(cards["cost"], {"cost_usd": 2.0, "sessions_by_provider": {"claude": 2, "codex": 1}})
        self.assertEqual(cards["window_share"], [{"provider": "claude", "share": 0.25}])
        self.assertEqual(cards["fix_attempts"], 2)
        self.assertEqual(cards["total_time_s"], 4 * 3600.0)

    def test_cards_window_share_null_sem_amostra(self) -> None:
        cards = detail_cards(self.detail_item(TokenCounts()), [], NOW)
        self.assertIsNone(cards["window_share"])
        self.assertIsNone(cards["tokens"]["cache_read_pct"])

    def test_cards_sem_uso(self) -> None:
        cards = detail_cards(item("a"), [], NOW)
        self.assertEqual(cards["fix_attempts"], 0)
        self.assertIsNone(cards["total_time_s"])
        self.assertEqual(cards["cost"], {"cost_usd": None, "sessions_by_provider": {}})

    def test_total_time_rodando_vai_ate_agora(self) -> None:
        running = item("a", [issue_run("a", status="running", start=at(3))])
        self.assertEqual(detail_cards(running, [node("s", start=at(4))], NOW)["total_time_s"], 4 * 3600.0)


if __name__ == "__main__":
    unittest.main()
