import asyncio
import dataclasses
import json
import os
import sqlite3
import tempfile
import unittest
from typing import Any

from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from software_factory.orchestration.activities import (
    IMPLEMENT_COMMAND_TIMEOUT_S,
    REPO_DIR,
    SandboxActivities,
)
from software_factory.providers.claude_code import SKILLS_DIR as SKILLS_DEST_DIR
from software_factory.providers.claude_code import ClaudeCodeProvider
from software_factory.orchestration.models import (
    Denial,
    RepoTarget,
    ReviewFinding,
    ReviewFixRequest,
    ReviewReport,
    ReviewRequest,
    ReviewRound,
    SessionResult,
)
from software_factory.orchestration.review_activities import (
    CORRECTNESS_PROMPT_PATH,
    REVIEW_FIX_PROMPT_PATH,
    REVIEW_LENS_TIMEOUT_S,
    REVIEW_TRIAGE_TIMEOUT_S,
    SECURITY_PROMPT_PATH,
    TRIAGE_PROMPT_PATH,
    ReviewActivities,
)
from software_factory.orchestration.review_prompts import (
    CORRECTNESS_PATH,
    REVIEW_DIR,
    SECURITY_PATH,
    delta_command,
)
from software_factory.orchestration.log_store import LogStore
from software_factory.orchestration.token_store import TokenStore
from tests.provider_fixtures import registry_for
from software_factory.providers.base import PROVIDER_USAGE_LIMIT
from tests.stream_samples import (
    DENIED_RESULT_EVENT,
    USAGE_LIMIT_REJECTED_EVENT,
    USAGE_LIMIT_RESULT_EVENT,
)
from tests.test_activities import (
    ISSUE,
    SETTINGS,
    TARGET,
    USAGE_EVENT,
    USAGE_RESET,
    FakeNotifier,
    FakeSandbox,
    stream,
)

BASE_SHA = "b" * 40
LENS_FINDING = {
    "severity": "important",
    "file": "app/login.py",
    "line": 7,
    "title": "Entrada sem validação",
    "detail": "O e-mail vai direto para a query.",
    "evidence": "app/login.py:7 monta a query com f-string.",
}
FINDING = {
    "lens": "security",
    "severity": "important",
    "file": "app/login.py",
    "line": 7,
    "title": "Entrada sem validação",
    "detail": "O e-mail vai direto para a query.",
    "decision": "fix",
    "reason": "Introduzido pela PR.",
}


def lens_json(summary: str, *findings: dict) -> str:
    return json.dumps({"summary": summary, "findings": list(findings)})


def triage_json(decision: str = "fix", summary: str = "Resumo da triagem.") -> str:
    return json.dumps(
        {"summary": summary, "decisions": [{"id": 1, "decision": decision, "reason": "Motivo."}]}
    )


def triage_response(text: str) -> str:
    return stream({"type": "result", "subtype": "success", "result": text})


async def tokens(repo: str) -> str:
    return "gh-token"


def _delta_patch(added: str) -> str:
    """Saída de `git log -p -U0` com uma linha adicionada em `src/app.py`."""
    return (
        "diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n"
        f"@@ -1 +1 @@\n+{added}\n"
    )


class TestReviewActivities(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeSandbox.reset()
        sandbox = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry_for(SETTINGS)
        )
        self.activities = ReviewActivities(sandbox)
        self.env = ActivityEnvironment()
        self.heartbeats: list[Any] = []
        self.env.on_heartbeat = lambda *details: self.heartbeats.append(details)
        self.request = ReviewRequest(
            sandbox_id="sbx-1", issue=ISSUE, base_sha=BASE_SHA, target=TARGET
        )
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "success", "result": "Relatório salvo."}
        )

    def triage_commands(self) -> list[str]:
        return [r["cmd"] for r in FakeSandbox.instance.commands.runs if TRIAGE_PROMPT_PATH in r["cmd"]]

    def claude_reviews(
        self,
        correctness_json: str | None = None,
        security_json: str | None = None,
        triage: str | None = None,
    ) -> list[str]:
        """Lentes gravam os relatórios JSON (default sem achados); devolve a ordem dos eventos."""
        if correctness_json is None:
            correctness_json = lens_json("Sem problemas de correção.")
        if security_json is None:
            security_json = lens_json("Sem problemas de segurança.")
        if triage is not None:
            FakeSandbox.instance.commands.responses[TRIAGE_PROMPT_PATH] = triage_response(triage)
        files = FakeSandbox.instance.files
        events: list[str] = []
        both_started = asyncio.Event()
        started: set[str] = set()

        async def hook(cmd: str) -> None:
            for name, prompt, out, content in (
                ("correctness", CORRECTNESS_PROMPT_PATH, CORRECTNESS_PATH, correctness_json),
                ("security", SECURITY_PROMPT_PATH, SECURITY_PATH, security_json),
            ):
                if prompt in cmd:
                    events.append(f"start:{name}")
                    started.add(name)
                    if len(started) == 2:
                        both_started.set()
                    # Sequencial trava aqui: a outra lente nunca começa.
                    await asyncio.wait_for(both_started.wait(), timeout=1)
                    if content is not None:
                        files.written[out] = content
                    events.append(f"end:{name}")
            if TRIAGE_PROMPT_PATH in cmd:
                events.append("triage")

        FakeSandbox.instance.commands.hook = hook
        return events

    def with_store(self) -> tuple[ReviewActivities, ActivityEnvironment, TokenStore]:
        """Atividades com banco de tokens; cada sessão emite um evento de uso (vira linha)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = TokenStore(os.path.join(tmp.name, "tokens.db"))
        sandbox = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry_for(SETTINGS),
            token_store=store,
        )  # fmt: skip
        env = ActivityEnvironment()
        env.info = dataclasses.replace(env.info, workflow_id="review-issue-abc")
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Relatório salvo."}
        )
        return ReviewActivities(sandbox), env, store

    def kind_and_round(self, store: TokenStore) -> list[tuple[str | None, int | None]]:
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        return conn.execute("SELECT session_kind, round FROM sessions").fetchall()

    async def test_review_sessions_record_kind_and_round(self) -> None:
        activities, env, store = self.with_store()
        self.claude_reviews(security_json=lens_json("S.", LENS_FINDING))
        FakeSandbox.instance.commands.responses[TRIAGE_PROMPT_PATH] = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": triage_json("reject")}
        )
        history = (ReviewRound(1, "A.", ()), ReviewRound(2, "B.", ()))
        request = dataclasses.replace(self.request, history=history)
        await env.run(activities.review_pull, request)
        self.assertEqual(len(self.triage_commands()), 1)
        self.assertEqual(
            sorted(self.kind_and_round(store)),
            [("lens_correctness", 3), ("lens_security", 3), ("triage", 3)],
        )

    async def test_parallel_lenses_have_distinct_session_logs(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = os.path.join(tmp.name, "factory.db")
        sandbox = SandboxActivities(
            dataclasses.replace(SETTINGS, log_dir=os.path.join(tmp.name, "logs")),
            tokens, sandbox_cls=FakeSandbox, registry=registry_for(SETTINGS),
            log_store=LogStore(db),
        )  # fmt: skip
        env = ActivityEnvironment()
        env.info = dataclasses.replace(env.info, workflow_id="review-issue-abc")
        self.claude_reviews()
        await env.run(ReviewActivities(sandbox).review_pull, self.request)
        conn = sqlite3.connect(db)
        self.addCleanup(conn.close)
        rows = conn.execute(
            "SELECT session_kind, session_key, log_path, status FROM session_logs"
            " ORDER BY session_kind"
        ).fetchall()
        self.assertEqual([r[0] for r in rows], ["lens_correctness", "lens_security"])
        self.assertEqual([r[3] for r in rows], ["completed", "completed"])
        self.assertNotEqual(rows[0][1], rows[1][1])
        self.assertNotEqual(rows[0][2], rows[1][2])
        for _, key, log_path, _ in rows:
            self.assertTrue(log_path.endswith(f"{key}.jsonl.gz"))

    async def test_review_fix_records_round(self) -> None:
        activities, env, store = self.with_store()
        request = ReviewFixRequest(
            sandbox_id="sbx-1", issue=ISSUE, round=2, findings=(ReviewFinding(**FINDING),),
            target=TARGET,
        )  # fmt: skip
        await env.run(activities.implement_review_fix, request)
        self.assertEqual(self.kind_and_round(store), [("review_fix", 2)])

    async def review_with_three_decisions(
        self, activities: ReviewActivities, env: ActivityEnvironment
    ) -> ReviewReport:
        """Rodada 2 com achados `note` (minor), `fix` e `reject` (decididos pela triagem)."""
        minor = {**LENS_FINDING, "severity": "minor", "title": "Nome ruim"}
        other = {**LENS_FINDING, "title": "Erro não tratado"}
        triage = json.dumps(
            {
                "summary": "Resumo.",
                "decisions": [
                    {"id": 2, "decision": "fix", "reason": "Introduzido pela PR."},
                    {"id": 3, "decision": "reject", "reason": "Falso positivo."},
                ],
            }
        )
        self.claude_reviews(
            correctness_json=lens_json("C.", minor, other),
            security_json=lens_json("S.", LENS_FINDING),
        )
        FakeSandbox.instance.commands.responses[TRIAGE_PROMPT_PATH] = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": triage}
        )
        request = dataclasses.replace(self.request, history=(ReviewRound(1, "A.", ()),))
        return await env.run(activities.review_pull, request)

    async def test_review_pull_records_round_decisions(self) -> None:
        activities, env, store = self.with_store()
        report = await self.review_with_three_decisions(activities, env)
        self.assertEqual(sorted(f.decision for f in report.findings), ["fix", "note", "reject"])
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        rows = conn.execute(
            "SELECT issue_id, workflow_id, run_id, round, fix, ask, issue, note, reject"
            " FROM review_rounds"
        ).fetchall()
        self.assertEqual(
            rows,
            [("abc", "review-issue-abc", env.info.workflow_run_id, 2, 1, 0, 0, 1, 1)],
        )

    async def test_review_pull_ignores_round_store_failure(self) -> None:
        activities, env, store = self.with_store()

        def broken(record: Any) -> None:
            raise sqlite3.OperationalError("database is locked")

        store.record_review_round = broken  # type: ignore[method-assign]
        report = await self.review_with_three_decisions(activities, env)
        self.assertEqual(sorted(f.decision for f in report.findings), ["fix", "note", "reject"])

    async def test_review_pull_notifies_usage(self) -> None:
        notifier = FakeNotifier()
        sandbox = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, usage_notifier=notifier,
            registry=registry_for(SETTINGS),
        )
        activities = ReviewActivities(sandbox)
        self.claude_reviews()
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Relatório salvo."}
        )
        await self.env.run(activities.review_pull, self.request)
        # Um watcher por sessão do Claude; o dedup entre elas é do Temporal (id por janela).
        self.assertGreaterEqual(len(notifier.alerts), 1)
        self.assertEqual({alert.resets_at for alert in notifier.alerts}, {USAGE_RESET})

    async def test_review_pull_uses_one_provider_for_lenses_and_triage(self) -> None:
        registry = registry_for(SETTINGS)
        build = registry.build
        calls: list[Any] = []

        def counting_build(name: str) -> Any:
            provider = build(name)
            calls.append(provider)
            return provider

        registry.build = counting_build  # type: ignore[method-assign]
        sandbox = SandboxActivities(SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry)
        self.claude_reviews(security_json=lens_json("S.", LENS_FINDING), triage=triage_json())
        await self.env.run(ReviewActivities(sandbox).review_pull, self.request)
        self.assertEqual(len(calls), 1)
        sessions = [r for r in FakeSandbox.instance.commands.runs if "claude -p" in r["cmd"]]
        self.assertEqual(len(sessions), 3)
        for run in sessions:
            self.assertEqual(run["envs"], {"ANTHROPIC_API_KEY": "anthropic-key"})

    async def test_review_pull_runs_lenses_in_parallel_then_triage(self) -> None:
        events = self.claude_reviews(
            security_json=lens_json("Achou um.", LENS_FINDING), triage=triage_json()
        )
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(
            report,
            ReviewReport(
                summary="Resumo da triagem.",
                findings=(
                    ReviewFinding(
                        **{**FINDING, "reason": "Motivo.", "evidence": LENS_FINDING["evidence"]}
                    ),
                ),
            ),
        )
        self.assertEqual(set(events[:2]), {"start:correctness", "start:security"})
        self.assertEqual(events[-1], "triage")
        runs = FakeSandbox.instance.commands.runs
        cmds = [r["cmd"] for r in runs]
        reset = next(i for i, c in enumerate(cmds) if f"rm -rf {REVIEW_DIR}" in c)
        fetch = next(i for i, c in enumerate(cmds) if "git fetch --depth 1" in c)
        first_lens = next(i for i, c in enumerate(cmds) if CORRECTNESS_PROMPT_PATH in c)
        self.assertLess(reset, fetch)
        self.assertLess(fetch, first_lens)
        lens_runs = [
            r for r in runs if "claude -p" in r["cmd"] and TRIAGE_PROMPT_PATH not in r["cmd"]
        ]
        self.assertEqual(len(lens_runs), 2)
        for run in lens_runs:
            self.assertEqual(run["timeout"], REVIEW_LENS_TIMEOUT_S)
            self.assertEqual(run["cwd"], REPO_DIR)
            self.assertIn('--allowedTools "Read,Grep,Glob,Skill,Bash,Write"', run["cmd"])
        (triage,) = [r for r in runs if TRIAGE_PROMPT_PATH in r["cmd"]]
        self.assertEqual(triage["timeout"], REVIEW_TRIAGE_TIMEOUT_S)
        written = FakeSandbox.instance.files.written
        self.assertIn(f"{SKILLS_DEST_DIR}/requesting-code-review/code-reviewer.md", written)
        self.assertIn(f"{SKILLS_DEST_DIR}/receiving-code-review/SKILL.md", written)
        self.assertTrue(self.heartbeats)

    async def test_review_pull_without_findings_skips_triage(self) -> None:
        self.claude_reviews()
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(self.triage_commands(), [])
        self.assertNotIn(TRIAGE_PROMPT_PATH, FakeSandbox.instance.files.written)
        self.assertEqual(report.findings, ())
        self.assertIn("Sem problemas de correção.", report.summary)
        self.assertIn("Sem problemas de segurança.", report.summary)

    async def test_review_pull_only_minor_skips_triage(self) -> None:
        minor = {**LENS_FINDING, "severity": "minor"}
        self.claude_reviews(correctness_json=lens_json("C.", minor))
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(self.triage_commands(), [])
        self.assertEqual([f.decision for f in report.findings], ["note"])

    async def test_review_pull_previous_fix_skips_triage(self) -> None:
        previous = ReviewRound(1, "Antes.", (ReviewFinding(**FINDING),))
        request = dataclasses.replace(self.request, history=(previous,))
        self.claude_reviews(security_json=lens_json("S.", LENS_FINDING))
        report = await self.env.run(self.activities.review_pull, request)
        self.assertEqual(self.triage_commands(), [])
        self.assertEqual([f.decision for f in report.findings], ["fix"])

    async def test_review_pull_ambiguous_runs_triage_without_tools(self) -> None:
        events = self.claude_reviews(
            security_json=lens_json("S.", LENS_FINDING), triage=triage_json("reject")
        )
        report = await self.env.run(self.activities.review_pull, self.request)
        (cmd,) = self.triage_commands()
        self.assertIn(' --tools ""', cmd)
        self.assertNotIn("--allowedTools", cmd)
        self.assertLess(events.index("end:correctness"), events.index("triage"))
        self.assertLess(events.index("end:security"), events.index("triage"))
        self.assertEqual(report.findings[0].decision, "reject")
        self.assertEqual(report.findings[0].evidence, LENS_FINDING["evidence"])
        self.assertEqual(report.summary, "Resumo da triagem.")
        self.assertIn("### Achado 1", FakeSandbox.instance.files.written[TRIAGE_PROMPT_PATH])

    async def test_review_pull_mixed_ids_across_lenses(self) -> None:
        minor = {**LENS_FINDING, "severity": "minor", "title": "Nome ruim"}
        triage = json.dumps(
            {
                "summary": "Resumo.",
                "decisions": [{"id": 2, "decision": "issue", "reason": "Fica para depois."}],
            }
        )
        self.claude_reviews(
            correctness_json=lens_json("C.", minor),
            security_json=lens_json("S.", LENS_FINDING),
            triage=triage,
        )
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(
            [(f.lens, f.decision) for f in report.findings],
            [("correctness", "note"), ("security", "issue")],
        )
        prompt = FakeSandbox.instance.files.written[TRIAGE_PROMPT_PATH]
        self.assertIn("### Achado 2: [security/important] **decida**", prompt)
        self.assertIn("### Achado 1: [correctness/minor] decidido em código", prompt)

    async def test_review_pull_invalid_lens_json_fails_non_retryable(self) -> None:
        self.claude_reviews(correctness_json="não é json")
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(self.activities.review_pull, self.request)
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(self.triage_commands(), [])

    async def test_review_pull_invalid_triage_fails_non_retryable(self) -> None:
        self.claude_reviews(security_json=lens_json("S.", LENS_FINDING), triage="sem json")
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(self.activities.review_pull, self.request)
        self.assertTrue(ctx.exception.non_retryable)

    async def test_review_pull_fetches_base_with_token_env_only(self) -> None:
        self.claude_reviews(security_json=lens_json("S.", LENS_FINDING), triage=triage_json())
        await self.env.run(self.activities.review_pull, self.request)
        runs = FakeSandbox.instance.commands.runs
        (fetch,) = [r for r in runs if "git fetch" in r["cmd"]]
        self.assertIn("github.com/acme/app.git", fetch["cmd"])
        self.assertIn(BASE_SHA, fetch["cmd"])
        self.assertEqual(fetch["envs"], {"GITHUB_TOKEN": "gh-token"})
        self.assertEqual(fetch["cwd"], REPO_DIR)
        for run in runs:
            self.assertNotIn("gh-token", run["cmd"])
            if run is not fetch:
                self.assertNotIn("GITHUB_TOKEN", str(run.get("envs", "")))
        written = FakeSandbox.instance.files.written
        for path in (CORRECTNESS_PROMPT_PATH, SECURITY_PROMPT_PATH, TRIAGE_PROMPT_PATH):
            self.assertIn(path, written)
            self.assertNotIn("gh-token", written[path])

    async def test_review_pull_fetches_from_target_repo(self) -> None:
        self.claude_reviews()
        request = dataclasses.replace(self.request, target=RepoTarget("acme/api", "x"))
        await self.env.run(self.activities.review_pull, request)
        (fetch,) = [r for r in FakeSandbox.instance.commands.runs if "git fetch" in r["cmd"]]
        self.assertIn("x-access-token:$GITHUB_TOKEN@github.com/acme/api.git", fetch["cmd"])

    async def test_review_pull_flags_sensitive_files_before_claude(self) -> None:
        self.claude_reviews()
        FakeSandbox.instance.commands.responses = {
            "git diff --name-only": "src/app.py\nCLAUDE.md\n.github/workflows/ci.yml\n"
        }
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(report.sensitive_files, ("CLAUDE.md", ".github/workflows/ci.yml"))
        runs = FakeSandbox.instance.commands.runs
        cmds = [r["cmd"] for r in runs]
        diff = next(i for i, c in enumerate(cmds) if "git diff --name-only" in c)
        fetch = next(i for i, c in enumerate(cmds) if "git fetch --depth 1" in c)
        first_claude = next(i for i, c in enumerate(cmds) if "claude -p" in c)
        self.assertLess(fetch, diff)
        self.assertLess(diff, first_claude)
        self.assertIn(f"git diff --name-only --no-renames {BASE_SHA} HEAD", cmds[diff])
        self.assertEqual(runs[diff]["cwd"], REPO_DIR)

    async def test_review_pull_flags_renamed_sensitive_file(self) -> None:
        # Com --no-renames, mover `.factory.toml` lista a remoção e a criação.
        self.claude_reviews()
        FakeSandbox.instance.commands.responses = {
            "git diff --name-only --no-renames": ".factory.toml\nconfig/factory.toml\n"
        }
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(report.sensitive_files, (".factory.toml",))

    async def test_review_pull_without_sensitive_files(self) -> None:
        self.claude_reviews()
        FakeSandbox.instance.commands.responses = {"git diff --name-only": "src/app.py\n"}
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertEqual(report.sensitive_files, ())

    async def test_review_pull_rejects_unsafe_base_sha(self) -> None:
        self.claude_reviews()
        request = ReviewRequest(
            sandbox_id="sbx-1", issue=ISSUE, base_sha="main; rm -rf /", target=TARGET
        )
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(self.activities.review_pull, request)
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(FakeSandbox.instance.commands.runs, [])

    # --- rodadas seguintes: delta, security condicional e régua ---

    PREV = "a" * 40

    def later_request(self, history: tuple[ReviewRound, ...] = ()) -> ReviewRequest:
        return dataclasses.replace(self.request, previous_sha=self.PREV, history=history)

    def delta_setup(self, patch: str, ancestor: str = "yes\n") -> None:
        FakeSandbox.instance.commands.responses.update(
            {"merge-base --is-ancestor": ancestor, "git log -p -U0": patch}
        )

    def cmds(self) -> list[str]:
        return [r["cmd"] for r in FakeSandbox.instance.commands.runs]

    async def test_first_round_is_full_review(self) -> None:
        events = self.claude_reviews()
        report = await self.env.run(self.activities.review_pull, self.request)
        self.assertFalse(any("merge-base --is-ancestor" in c for c in self.cmds()))
        self.assertIn("start:correctness", events)
        self.assertIn("start:security", events)
        self.assertEqual(report.delta_base, "")
        self.assertIs(report.security_skipped, False)

    async def test_later_round_uses_branch_only_delta(self) -> None:
        events = self.claude_reviews()
        self.delta_setup(_delta_patch("x = subprocess.run(a)"))
        report = await self.env.run(self.activities.review_pull, self.later_request())
        runs = FakeSandbox.instance.commands.runs
        ancestor = next(r for r in runs if "merge-base --is-ancestor" in r["cmd"])
        self.assertIn(f"git merge-base --is-ancestor {self.PREV} HEAD", ancestor["cmd"])
        self.assertEqual(ancestor["cwd"], REPO_DIR)
        log = next(r for r in runs if "git log -p -U0" in r["cmd"])
        self.assertIn(
            f"git log -p -U0 --cc --first-parent --no-renames --format= {self.PREV}..HEAD", log["cmd"]
        )
        self.assertEqual(log["cwd"], REPO_DIR)
        self.assertIn(
            delta_command(self.PREV), FakeSandbox.instance.files.written[CORRECTNESS_PROMPT_PATH]
        )
        self.assertIn("start:correctness", events)
        self.assertIn("start:security", events)
        self.assertEqual(report.delta_base, self.PREV)
        self.assertIs(report.security_skipped, False)

    async def test_later_round_skips_security_without_risk(self) -> None:
        # Só a correctness roda: o hook de claude_reviews espera as duas, então grava à mão.
        FakeSandbox.instance.files.written[CORRECTNESS_PATH] = lens_json(
            "C.", {**LENS_FINDING, "severity": "minor"}
        )
        self.delta_setup(_delta_patch("x = 1"))
        report = await self.env.run(self.activities.review_pull, self.later_request())
        self.assertFalse(any(SECURITY_PROMPT_PATH in c for c in self.cmds()))
        self.assertTrue(any(CORRECTNESS_PROMPT_PATH in c for c in self.cmds()))
        self.assertIs(report.security_skipped, True)
        self.assertEqual([f.lens for f in report.findings], ["correctness"])

    async def test_later_round_runs_security_for_open_security_finding(self) -> None:
        previous = ReviewRound(1, "Antes.", (ReviewFinding(**FINDING),), reviewed_sha=self.PREV)
        self.claude_reviews()
        self.delta_setup(_delta_patch("x = 1"))
        report = await self.env.run(self.activities.review_pull, self.later_request((previous,)))
        self.assertTrue(any(SECURITY_PROMPT_PATH in c for c in self.cmds()))
        self.assertIs(report.security_skipped, False)

    async def test_later_round_empty_delta(self) -> None:
        FakeSandbox.instance.files.written[CORRECTNESS_PATH] = lens_json("C.")
        self.delta_setup("")
        report = await self.env.run(self.activities.review_pull, self.later_request())
        self.assertTrue(any(CORRECTNESS_PROMPT_PATH in c for c in self.cmds()))
        self.assertFalse(any(SECURITY_PROMPT_PATH in c for c in self.cmds()))
        self.assertIs(report.security_skipped, True)
        self.assertEqual(report.findings, ())

    async def test_later_round_not_ancestor_falls_back_to_full(self) -> None:
        events = self.claude_reviews(correctness_json=lens_json("C.", LENS_FINDING))
        self.delta_setup("", ancestor="no\n")
        report = await self.env.run(self.activities.review_pull, self.later_request())
        self.assertIn("start:security", events)
        self.assertFalse(any("git log -p -U0" in c for c in self.cmds()))
        prompt = FakeSandbox.instance.files.written[CORRECTNESS_PROMPT_PATH]
        self.assertIn(BASE_SHA, prompt)
        self.assertNotIn(delta_command(self.PREV), prompt)
        self.assertEqual(report.delta_base, "")
        self.assertIs(report.security_skipped, False)
        self.assertEqual(self.triage_commands(), [])
        self.assertEqual([f.decision for f in report.findings], ["issue"])

    async def test_later_round_new_important_is_issue_without_triage(self) -> None:
        self.claude_reviews(correctness_json=lens_json("C.", LENS_FINDING))
        self.delta_setup(_delta_patch("x = subprocess.run(a)"))
        report = await self.env.run(self.activities.review_pull, self.later_request())
        self.assertEqual(self.triage_commands(), [])
        self.assertEqual([f.decision for f in report.findings], ["issue"])

    async def test_later_round_triage_cannot_fix_rejected_important(self) -> None:
        rejected = ReviewRound(
            1, "Antes.", (ReviewFinding(**{**FINDING, "decision": "reject"}),), reviewed_sha=self.PREV
        )
        self.claude_reviews(security_json=lens_json("S.", LENS_FINDING), triage=triage_json("fix"))
        self.delta_setup(_delta_patch("x = subprocess.run(a)"))
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(self.activities.review_pull, self.later_request((rejected,)))
        self.assertTrue(ctx.exception.non_retryable)

    async def test_later_round_still_flags_sensitive_files_on_full_diff(self) -> None:
        self.claude_reviews()
        self.delta_setup(_delta_patch("x = subprocess.run(a)"))
        FakeSandbox.instance.commands.responses["git diff --name-only"] = "CLAUDE.md\n"
        report = await self.env.run(self.activities.review_pull, self.later_request())
        self.assertTrue(
            any(f"git diff --name-only --no-renames {BASE_SHA} HEAD" in c for c in self.cmds())
        )
        self.assertEqual(report.sensitive_files, ("CLAUDE.md",))

    async def test_review_pull_rejects_unsafe_previous_sha(self) -> None:
        self.claude_reviews()
        request = dataclasses.replace(self.request, previous_sha="a; rm -rf /")
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(self.activities.review_pull, request)
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(FakeSandbox.instance.commands.runs, [])

    async def test_review_pull_missing_lens_report_raises(self) -> None:
        # Nenhuma lente grava o relatório (sem hook).
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(self.activities.review_pull, self.request)
        self.assertIn("não salvou o relatório", str(ctx.exception))
        self.assertFalse(ctx.exception.non_retryable)
        self.assertEqual(self.triage_commands(), [])

    async def test_review_pull_lens_failure_raises(self) -> None:
        self.claude_reviews()
        FakeSandbox.instance.commands.responses = {
            SECURITY_PROMPT_PATH: stream({"type": "result", "subtype": "error_max_turns"})
        }
        with self.assertRaises(ApplicationError):
            await self.env.run(self.activities.review_pull, self.request)
        cmds = [r["cmd"] for r in FakeSandbox.instance.commands.runs]
        self.assertFalse(any(TRIAGE_PROMPT_PATH in c for c in cmds))

    async def test_review_pull_lens_usage_limit_raises_provider_usage_limit(self) -> None:
        security_cancelled = asyncio.Event()

        async def hook(cmd: str) -> None:
            if SECURITY_PROMPT_PATH in cmd:
                try:
                    await asyncio.sleep(60)
                except asyncio.CancelledError:
                    security_cancelled.set()
                    raise

        FakeSandbox.instance.commands.hook = hook
        FakeSandbox.instance.commands.responses = {
            CORRECTNESS_PROMPT_PATH: stream(USAGE_LIMIT_REJECTED_EVENT, USAGE_LIMIT_RESULT_EVENT)
        }
        with self.assertRaises(ApplicationError) as ctx:
            await asyncio.wait_for(
                self.env.run(self.activities.review_pull, self.request), timeout=10
            )
        self.assertEqual(ctx.exception.type, PROVIDER_USAGE_LIMIT)
        self.assertEqual(ctx.exception.details[0]["provider"], "claude")
        self.assertTrue(security_cancelled.is_set())
        cmds = [r["cmd"] for r in FakeSandbox.instance.commands.runs]
        self.assertFalse(any(TRIAGE_PROMPT_PATH in c for c in cmds))

    async def test_implement_review_fix_returns_notes(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "success", "result": "Corrigi o achado 1."}
        )
        request = ReviewFixRequest(
            sandbox_id="sbx-1",
            issue=ISSUE,
            round=1,
            findings=(ReviewFinding(**FINDING),),
            target=RepoTarget("acme/app", "npm test"),
        )
        notes = await self.env.run(self.activities.implement_review_fix, request)
        self.assertEqual(notes, SessionResult("Corrigi o achado 1."))
        written = FakeSandbox.instance.files.written
        self.assertIn("Entrada sem validação", written[REVIEW_FIX_PROMPT_PATH])
        self.assertIn(f"{SKILLS_DEST_DIR}/receiving-code-review/SKILL.md", written)
        (run,) = FakeSandbox.instance.commands.runs
        self.assertIn(REVIEW_FIX_PROMPT_PATH, run["cmd"])
        self.assertIn("--permission-mode bypassPermissions", run["cmd"])
        self.assertIn("`.claude/settings*.json`", written[REVIEW_FIX_PROMPT_PATH])
        self.assertEqual(run["timeout"], IMPLEMENT_COMMAND_TIMEOUT_S)
        self.assertIn("`npm test`", written[REVIEW_FIX_PROMPT_PATH])

    async def test_implement_review_fix_reports_denial(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(DENIED_RESULT_EVENT)
        request = ReviewFixRequest(
            sandbox_id="sbx-1",
            issue=ISSUE,
            round=1,
            findings=(ReviewFinding(**FINDING),),
            target=RepoTarget("acme/app", "npm test"),
        )
        result = await self.env.run(self.activities.implement_review_fix, request)
        self.assertEqual(result.denied, (Denial("Edit", ".claude/commands/research-week.md"),))

    async def test_prepare_sandbox_copies_review_skills(self) -> None:
        await ClaudeCodeProvider({}, REPO_DIR).prepare_sandbox(FakeSandbox.instance)
        written = FakeSandbox.instance.files.written
        for path in (
            "requesting-code-review/SKILL.md",
            "requesting-code-review/code-reviewer.md",
            "requesting-code-review/LICENSE",
            "receiving-code-review/SKILL.md",
            "receiving-code-review/LICENSE",
        ):
            self.assertIn(f"{SKILLS_DEST_DIR}/{path}", written)


if __name__ == "__main__":
    unittest.main()
