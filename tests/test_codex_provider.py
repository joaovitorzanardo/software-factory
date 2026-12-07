"""CodexProvider: comandos por perfil, preparo do sandbox, fim de sessão e limite de uso."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from typing import Any

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.activities import (
    ANALYZE_ACCESS,
    ANALYZE_PROMPT_PATH,
    CONFLICT_PROMPT_PATH,
    FIX_PROMPT_PATH,
    IMPLEMENT_PROMPT_PATH,
    PROMPT_PATH,
    CONFLICTS_ACCESS,
    FIX_ACCESS,
    IMPLEMENT_ACCESS,
    REPO_DIR,
    plan_access,
)
from software_factory.orchestration.review_activities import (
    CORRECTNESS_PROMPT_PATH,
    LENS_CORRECTNESS_ACCESS,
    LENS_SECURITY_ACCESS,
    REVIEW_FIX_ACCESS,
    REVIEW_FIX_PROMPT_PATH,
    SECURITY_PROMPT_PATH,
    TRIAGE_ACCESS,
    TRIAGE_PROMPT_PATH,
)
from software_factory.providers.base import AuthKind, SessionKind, Tool, no_tools, read_only, write
from software_factory.providers.codex import CODEX_HOME, SKILLS_DIR, CodexProvider
from software_factory.providers.codex_auth import CodexAuthFile
from software_factory.providers import codex_stream
from software_factory.providers.codex_stream import TokenMeter
from tests.test_activities import FakeSandbox

MODEL = "gpt-6.2-sol"
THREAD = "01a2373f-e9a9-74e0-a895-4e34a8d43716"
SAMPLES = Path(__file__).parent / "codex_samples"
PREFIX = f"codex exec --json --disable plugins -m {MODEL}"
BYPASS = f"{PREFIX} --dangerously-bypass-approvals-and-sandbox -"
NET = "-c sandbox_workspace_write.network_access=true"


def provider(**kwargs: Any) -> CodexProvider:
    kwargs.setdefault("api_key", "k")
    return CodexProvider(model=MODEL, repo_dir=REPO_DIR, **kwargs)


def sample(name: str) -> str:
    return (SAMPLES / name).read_text()


class TestCommands(unittest.TestCase):
    def test_commands_per_access(self) -> None:
        p = provider()
        wd = "--skip-git-repo-check -C"
        cases = {
            "plan": (
                PROMPT_PATH,
                plan_access("ENG-12"),
                f"cat /home/user/prompt.md | {PREFIX} {wd} /home/user/plan-out --sandbox workspace-write -",
            ),
            "implement": (
                IMPLEMENT_PROMPT_PATH, IMPLEMENT_ACCESS,
                f"cat /home/user/implement-prompt.md | {BYPASS}",
            ),
            "analyze": (
                ANALYZE_PROMPT_PATH,
                ANALYZE_ACCESS,
                f"cat /home/user/analyze-prompt.md | {PREFIX} {wd} /home/user/fix --sandbox workspace-write {NET} -",
            ),
            "fix": (FIX_PROMPT_PATH, FIX_ACCESS, f"cat /home/user/fix-prompt.md | {BYPASS}"),
            "conflicts": (
                CONFLICT_PROMPT_PATH, CONFLICTS_ACCESS, f"cat /home/user/conflict-prompt.md | {BYPASS}"
            ),
            "lens_correctness": (
                CORRECTNESS_PROMPT_PATH,
                LENS_CORRECTNESS_ACCESS,
                f"cat /home/user/review-correctness-prompt.md | {PREFIX} {wd} /home/user/review --sandbox workspace-write {NET} -",
            ),
            "lens_security": (
                SECURITY_PROMPT_PATH,
                LENS_SECURITY_ACCESS,
                f"cat /home/user/review-security-prompt.md | {PREFIX} {wd} /home/user/review --sandbox workspace-write {NET} -",
            ),
            "triage": (
                TRIAGE_PROMPT_PATH,
                TRIAGE_ACCESS,
                f"cat /home/user/review-triage-prompt.md | {PREFIX} --disable shell_tool {wd} /tmp --sandbox read-only -",
            ),
            "review_fix": (
                REVIEW_FIX_PROMPT_PATH, REVIEW_FIX_ACCESS, f"cat /home/user/review-fix-prompt.md | {BYPASS}"
            ),
        }
        for name, (path, access, expected) in cases.items():
            with self.subTest(session=name):
                self.assertEqual(p.command(path, access), expected)

    def test_no_tools_disables_shell_outside_repo(self) -> None:
        cmd = provider().command("/p.md", no_tools(kind=SessionKind.TRIAGE))
        self.assertIn(" --disable shell_tool ", cmd)
        self.assertIn(" --sandbox read-only ", cmd)
        self.assertIn(" --skip-git-repo-check -C /tmp ", cmd)
        self.assertTrue(cmd.endswith(" -"))

    def test_plain_read_only(self) -> None:
        self.assertEqual(
            provider().command("/p.md", read_only(kind=SessionKind.PLAN)),
            f"cat /p.md | {PREFIX} --sandbox read-only -",
        )

    def test_output_dir_without_shell_has_no_network(self) -> None:
        cmd = provider().command("/p.md", read_only(Tool.WRITE, output_dir="/home/user/o", kind=SessionKind.PLAN))
        self.assertNotIn("network_access", cmd)

    def test_write_disallowed_raises(self) -> None:
        with self.assertRaises(ValueError):
            provider().command("/p.md", write(disallowed=(Tool.SHELL,), kind=SessionKind.IMPLEMENT))

    def test_model_per_kind(self) -> None:
        p = provider(models={SessionKind.TRIAGE: "gpt-mini"})
        self.assertIn(" -m gpt-mini ", p.command("/p.md", read_only(kind=SessionKind.TRIAGE)))
        self.assertIn(f" -m {MODEL} ", p.command("/p.md", write(kind=SessionKind.IMPLEMENT)))
        self.assertEqual(p.model_for(SessionKind.TRIAGE), "gpt-mini")
        self.assertEqual(p.model_for(SessionKind.PLAN), MODEL)

    def test_model_is_shell_quoted(self) -> None:
        p = provider(models={SessionKind.TRIAGE: "gpt[x]"})
        self.assertIn(" -m 'gpt[x]' ", p.command("/p.md", read_only(kind=SessionKind.TRIAGE)))

    def test_token_meter_uses_kind_model(self) -> None:
        meter = provider(models={SessionKind.TRIAGE: "gpt-mini"}).token_meter(SessionKind.TRIAGE)
        meter.feed(sample("session_ok.jsonl"))
        usage = meter.usage()
        assert usage is not None
        self.assertEqual(usage.model, "gpt-mini")

    def test_output_path(self) -> None:
        self.assertEqual(
            provider().output_path("/home/user/repo/docs/x/ENG-12.md"), "/home/user/plan-out/ENG-12.md"
        )


class TestCredentials(unittest.TestCase):
    def test_requires_exactly_one_credential(self) -> None:
        with TemporaryDirectory() as d:
            auth = CodexAuthFile(Path(d) / "auth.json")
            with self.assertRaises(ValueError):
                CodexProvider(model=MODEL, repo_dir=REPO_DIR)
            with self.assertRaises(ValueError):
                CodexProvider(model=MODEL, repo_dir=REPO_DIR, api_key="k", auth=auth)

    def test_sandbox_env_api_key(self) -> None:
        self.assertEqual(
            provider().sandbox_env(), {"CODEX_HOME": CODEX_HOME, "CODEX_API_KEY": "k"}
        )

    def test_sandbox_env_account_has_no_key(self) -> None:
        with TemporaryDirectory() as d:
            p = provider(api_key=None, auth=CodexAuthFile(Path(d) / "auth.json"))
            self.assertEqual(p.sandbox_env(), {"CODEX_HOME": CODEX_HOME})
            self.assertEqual(p.secret_values(), ())

    def test_auth_kind_from_credential(self) -> None:
        self.assertEqual(provider(api_key="k").auth_kind, AuthKind.API_KEY)
        with TemporaryDirectory() as d:
            p = provider(api_key=None, auth=CodexAuthFile(Path(d) / "auth.json"))
            self.assertEqual(p.auth_kind, AuthKind.SUBSCRIPTION)

    def test_secret_values_skip_codex_home(self) -> None:
        self.assertEqual(provider().secret_values(), ("k",))


class TestSandbox(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_installs_pinned_version_skills_and_auth(self) -> None:
        with TemporaryDirectory() as d:
            path = Path(d) / "auth.json"
            path.write_text('{"tokens": {}}')
            p = provider(api_key=None, auth=CodexAuthFile(path))
            sandbox = FakeSandbox()
            await p.prepare_sandbox(sandbox)
            cmds = [r["cmd"] for r in sandbox.commands.runs]
            self.assertTrue(any("@openai/codex@0.173.0" in c for c in cmds))
            install = next(r for r in sandbox.commands.runs if "npm i -g" in r["cmd"])
            self.assertEqual(install["timeout"], 180)
            self.assertIn(
                f"{CODEX_HOME}/skills/writing-plans/SKILL.md", sandbox.files.written
            )
            self.assertEqual(sandbox.files.written[f"{CODEX_HOME}/auth.json"], '{"tokens": {}}')
            self.assertTrue(any("chmod 600" in c and "auth.json" in c for c in cmds))

    async def test_prepare_retries_install_then_succeeds(self) -> None:
        sandbox = FakeSandbox()
        attempts: list[str] = []
        original = sandbox.commands.run

        async def flaky(cmd: str, **kwargs: Any) -> Any:
            if "npm i -g" in cmd:
                attempts.append(cmd)
                if len(attempts) < 3:
                    raise RuntimeError("npm caiu")
            return await original(cmd, **kwargs)

        sandbox.commands.run = flaky  # type: ignore[method-assign]
        with mock.patch("software_factory.providers.codex._INSTALL_BACKOFF_S", 0):
            await provider().prepare_sandbox(sandbox)
        self.assertEqual(len(attempts), 3)
        self.assertIn(f"{CODEX_HOME}/skills/writing-plans/SKILL.md", sandbox.files.written)

    async def test_prepare_raises_after_three_install_failures(self) -> None:
        sandbox = FakeSandbox()
        attempts: list[str] = []

        async def broken(cmd: str, **kwargs: Any) -> Any:
            attempts.append(cmd)
            raise RuntimeError("npm caiu")

        sandbox.commands.run = broken  # type: ignore[method-assign]
        with mock.patch("software_factory.providers.codex._INSTALL_BACKOFF_S", 0):
            with self.assertRaisesRegex(RuntimeError, "npm caiu"):
                await provider().prepare_sandbox(sandbox)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(sandbox.files.written, {})

    async def test_prepare_api_key_writes_no_auth(self) -> None:
        sandbox = FakeSandbox()
        await provider().prepare_sandbox(sandbox)
        self.assertNotIn(f"{CODEX_HOME}/auth.json", sandbox.files.written)

    def meter(self) -> TokenMeter:
        meter = TokenMeter(MODEL)
        meter.feed(sample("session_ok.jsonl"))
        return meter

    async def test_finish_session_picks_rollout_by_thread_id(self) -> None:
        sandbox = FakeSandbox()
        sandbox.commands.stdout = "rollout-lines"
        out = await provider().finish_session(sandbox, self.meter())
        self.assertEqual(out, "rollout-lines")
        cmd = sandbox.commands.runs[0]["cmd"]
        self.assertIn(THREAD, cmd)
        self.assertIn(f"{CODEX_HOME}/sessions", cmd)
        self.assertEqual(sandbox.commands.runs[0]["timeout"], 60)

    async def test_finish_session_warns_when_rollout_not_found(self) -> None:
        sandbox = FakeSandbox()
        sandbox.commands.stdout = "__no_rollout__\n"
        with self.assertLogs("software_factory.providers.codex", level="WARNING") as logs:
            out = await provider().finish_session(sandbox, self.meter())
        self.assertEqual(out, "")
        self.assertIn("rollout", "\n".join(logs.output))
        self.assertNotIn(THREAD, "\n".join(logs.output))

    async def test_finish_session_without_thread_returns_empty(self) -> None:
        sandbox = FakeSandbox()
        out = await provider().finish_session(sandbox, TokenMeter(MODEL))
        self.assertEqual(out, "")
        self.assertEqual(sandbox.commands.runs, [])

    async def test_finish_session_writes_back_auth(self) -> None:
        with TemporaryDirectory() as d:
            path = Path(d) / "auth.json"
            path.write_text(
                '{"last_refresh": "2026-01-01T00:00:00Z", "tokens": {"refresh_token": "old"}}'
            )
            new = '{"last_refresh": "2026-02-01T00:00:00Z", "tokens": {"refresh_token": "new"}}'
            sandbox = FakeSandbox()
            sandbox.files.written[f"{CODEX_HOME}/auth.json"] = new
            await provider(api_key=None, auth=CodexAuthFile(path)).finish_session(
                sandbox, self.meter()
            )
            self.assertEqual(path.read_text(), new)

    async def test_finish_session_never_raises(self) -> None:
        sandbox = FakeSandbox()

        async def boom(cmd: str, **kwargs: Any) -> None:
            raise RuntimeError("segredo-do-rollout")

        sandbox.commands.run = boom  # type: ignore[method-assign]
        with self.assertLogs("software_factory.providers.codex", level="WARNING") as logs:
            out = await provider().finish_session(sandbox, self.meter())
        self.assertEqual(out, "")
        self.assertNotIn("segredo-do-rollout", "\n".join(logs.output))

    async def test_stop_session_command(self) -> None:
        sandbox = FakeSandbox()
        await provider().stop_session(sandbox)
        run = sandbox.commands.runs[0]
        self.assertEqual(run["cmd"], "pkill -TERM -f '[c]odex exec' || true")
        self.assertEqual(run["timeout"], 60)


class TestUsageLimit(unittest.TestCase):
    def test_no_limit_is_noop(self) -> None:
        provider().check_usage_limit(sample("session_ok.jsonl"), "")

    def test_check_usage_limit_raises_provider_usage_limit(self) -> None:
        stdout = '{"type":"error","message":"You\'ve hit your usage limit. Try again later."}\n'
        with self.assertRaises(ApplicationError) as ctx:
            provider().check_usage_limit(stdout, "")
        self.assertEqual(ctx.exception.type, "ProviderUsageLimit")
        self.assertEqual(ctx.exception.details[0]["provider"], "codex")
        self.assertEqual(ctx.exception.details[0]["reason"], "unknown")


class TestLogFormatter(unittest.TestCase):
    def test_log_formatter_is_codex_formatter(self) -> None:
        fmt = provider().log_formatter()
        self.assertIsInstance(fmt, codex_stream.LogFormatter)
        item = {"type": "command_execution", "command": f"cat {SKILLS_DIR}/tdd/SKILL.md"}
        fmt.feed(json.dumps({"type": "item.started", "item": item}) + "\n")
        self.assertEqual(fmt.skills(), ("tdd",))


if __name__ == "__main__":
    unittest.main()
