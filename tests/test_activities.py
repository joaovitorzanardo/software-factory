import asyncio
import gzip
import json
import logging
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable
from unittest import mock

from e2b import CommandExitException, FileNotFoundException, TimeoutException
from e2b.retry import resolve_idempotency_key
from temporalio.activity import ActivityCancellationDetails
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from software_factory.orchestration.worker import log_session_models, warn_missing_credential
from software_factory.providers.config_store import ProviderConfig, ProviderStore
from software_factory.providers.registry import ProviderRegistry
from software_factory.providers.credentials import CredentialKind, EnvCredentials
from software_factory.config import FactorySettings
from software_factory.orchestration.activities import (
    ANALYSIS_PATH,
    CONFLICT_PROMPT_PATH,
    build_resolve_conflicts_prompt,
    FIX_DIR,
    FIX_PLAN_PATH,
    FIX_PROMPT_PATH,
    ANALYZE_PROMPT_PATH,
    IMPLEMENT_PROMPT_PATH,
    QUESTION_PATH,
    REPO_DIR,
    RESUME_NOTE,
    SandboxActivities,
    ANALYZE_ACCESS,
    session_status,
    CONFLICTS_ACCESS,
    FIX_ACCESS,
    IMPLEMENT_ACCESS,
    SECURITY_CHECKLIST,
    _NO_TEST_TAMPERING,
    _self_review_section,
    build_analyze_prompt,
    build_fix_prompt,
    build_implement_prompt,
    build_plan_prompt,
    plan_access,
    plan_path,
)
from software_factory.orchestration.review_activities import (
    LENS_CORRECTNESS_ACCESS,
    REVIEW_FIX_ACCESS,
)
from software_factory.providers.base import (
    SessionKind,
    PROVIDER_USAGE_LIMIT,
    SESSION_SUMMARY_CAP,
    LimitReason,
    parse_usage_limit,
    usage_limit_error,
)
from software_factory.providers.claude_code import (
    SKILLS_DIR as SKILLS_DEST_DIR,
    ClaudeCodeProvider,
    parse_session_result,
)

from software_factory.orchestration.failure_signature import (
    TIMEOUT_SIGNATURE_TEXT,
    failure_signature,
)
from software_factory.orchestration.token_store import TokenStore
from software_factory.orchestration.log_store import LogStore, SessionStatus
from software_factory.orchestration.session_log import (
    LogEntry,
    LogLevel,
    SessionLogWriter,
    TestOutputLog,
    finish_line,
)
from software_factory.providers.codex import SKILLS_DIR as CODEX_SKILLS_DIR, CodexProvider
from software_factory.providers.limit_store import ProviderLimit, ProviderLimitStore
from software_factory.orchestration.models import (
    AnalyzeRequest,
    CloneBranchRequest,
    CloneRepoRequest,
    Clarification,
    CommitImplementationRequest,
    CommitPlanRequest,
    ConflictResolution,
    Denial,
    FixAnalysis,
    FixAttempt,
    FixRequest,
    ImplementRequest,
    PlanIssueInput,
    PlanRequest,
    SplitLimits,
    RepoTarget,
    ResolveConflictsRequest,
    RunTestsRequest,
    SessionResult,
    ProviderAvailability,
    ProviderAvailabilityRequest,
    StopSessionRequest,
    TestRunResult,
    UsageAlert,
)
from software_factory.orchestration.token_usage import SessionUsage, TokenCounts
from tests.provider_fixtures import TEST_KEY, registry_for
from tests.stream_samples import (
    ASSISTANT_EVENT,
    BYPASS_RESULT_EVENT,
    DENIED_RESULT_EVENT,
    INIT_EVENT,
    MODEL_NOT_FOUND_ASSISTANT_EVENT,
    MODEL_NOT_FOUND_RESULT_EVENT,
    RESULT_EVENT,
    USAGE_LIMIT_REJECTED_EVENT,
    USAGE_LIMIT_RESULT_EVENT,
)

SETTINGS = FactorySettings(
    e2b_api_key="e2b-key",
    credentials=EnvCredentials(anthropic_api_key="anthropic-key"),
    github_app_id="123",
    github_app_private_key="-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----",
    linear_api_key="lin-key",
)

PEM = "-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----\n"
KEY_PATH = ""
_key_dir = tempfile.TemporaryDirectory()


def setUpModule() -> None:
    global KEY_PATH
    KEY_PATH = os.path.join(_key_dir.name, "app.pem")
    with open(KEY_PATH, "w") as f:
        f.write(PEM)


def tearDownModule() -> None:
    _key_dir.cleanup()


async def tokens(repo: str) -> str:
    return "gh-token"


CODEX_SESSION_OK = (Path(__file__).parent / "codex_samples" / "session_ok.jsonl").read_text()

TARGET = RepoTarget("acme/app", "python -m pytest")

ISSUE = PlanIssueInput(
    issue_id="issue-1",
    identifier="ENG-12",
    title="Adicionar login",
    description="Login com e-mail e senha.",
    url="https://linear.app/acme/issue/ENG-12",
)


@dataclass
class FakeResult:
    stdout: str
    exit_code: int = 0


@dataclass
class FakeCommands:
    stdout: str = ""
    # substring do comando -> stdout; a primeira chave contida no comando vence.
    responses: dict[str, str] = field(default_factory=dict)
    # substring do comando -> (stdout, stderr, exit_code): levanta CommandExitException.
    fail: dict[str, tuple[str, str, int]] = field(default_factory=dict)
    on_run: Callable[[str], None] | None = None
    # Awaited antes de responder: deixa o teste observar comandos concorrentes.
    hook: Callable[[str], Awaitable[None]] | None = None
    runs: list[dict[str, Any]] = field(default_factory=list)

    async def run(self, cmd: str, **kwargs: Any) -> FakeResult:
        self.runs.append({"cmd": cmd, **kwargs})
        if self.hook:
            await self.hook(cmd)
        failure = next((out for key, out in self.fail.items() if key in cmd), None)
        if failure:
            stdout, stderr, exit_code = failure
            # Como no E2B: o stdout é transmitido antes de o comando sair com erro.
            on_stdout = kwargs.get("on_stdout")
            if on_stdout and stdout:
                on_stdout(stdout)
            on_stderr = kwargs.get("on_stderr")
            if on_stderr and stderr:
                on_stderr(stderr)
            raise CommandExitException(
                stderr=stderr, stdout=stdout, exit_code=exit_code, error=None
            )
        stdout = next((out for key, out in self.responses.items() if key in cmd), self.stdout)
        on_stdout = kwargs.get("on_stdout")
        if on_stdout and stdout:
            on_stdout(stdout)
        if self.on_run:
            self.on_run(cmd)
        return FakeResult(stdout=stdout)


@dataclass
class FakeFiles:
    existing: set[str] = field(default_factory=set)
    written: dict[str, str] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)

    async def exists(self, path: str, **kwargs: Any) -> bool:
        return path in self.existing or path in self.written

    async def write(self, path: str, data: str, **kwargs: Any) -> None:
        self.written[path] = data

    async def read(self, path: str, **kwargs: Any) -> str:
        try:
            return self.written[path]
        except KeyError:
            raise FileNotFoundException(path) from None

    async def remove(self, path: str, **kwargs: Any) -> None:
        self.written.pop(path, None)
        self.existing.discard(path)
        self.removed.append(path)


class FakeSandbox:
    """Imita o AsyncSandbox do E2B; o estado fica na classe para o teste inspecionar."""

    instance: "FakeSandbox"
    create_calls: list[dict[str, Any]]
    killed: list[str]

    def __init__(self, sandbox_id: str = "sbx-1") -> None:
        self.sandbox_id = sandbox_id
        self.commands = FakeCommands()
        self.files = FakeFiles()

    @classmethod
    def reset(cls) -> None:
        cls.instance = cls()
        cls.create_calls = []
        cls.killed = []

    @classmethod
    async def create(cls, **kwargs: Any) -> "FakeSandbox":
        cls.create_calls.append(kwargs)
        return cls.instance

    @classmethod
    async def connect(cls, sandbox_id: str, **kwargs: Any) -> "FakeSandbox":
        assert sandbox_id == cls.instance.sandbox_id
        return cls.instance

    @classmethod
    async def kill(cls, sandbox_id: str, **kwargs: Any) -> bool:
        cls.killed.append(sandbox_id)
        return True


PLAN_FILE = f"{REPO_DIR}/docs/superpowers/plans/ENG-12.md"
SKILL_DEST = f"{SKILLS_DEST_DIR}/writing-plans/SKILL.md"


def stream(*events: dict[str, Any]) -> str:
    return "\n".join(json.dumps(event) for event in events) + "\n"


USAGE_RESET = 1795440000
USAGE_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed_warning",
        "unifiedWindows": {"five_hour": {"utilization": 0.85, "resetsAt": USAGE_RESET}},
    },
}


RESULT_EVENT_OK = {**RESULT_EVENT, "subtype": "success", "result": "Ok.", "is_error": False}


class FakeNotifier:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.alerts: list[UsageAlert] = []

    async def notify(self, alert: UsageAlert) -> bool:
        self.alerts.append(alert)
        if self.error:
            raise self.error
        return True


BASE_ENV = {
    "E2B_API_KEY": "e2b-key",
    "ANTHROPIC_API_KEY": "anthropic-key",
    "GITHUB_APP_ID": "123",
    "LINEAR_API_KEY": "lin-key",
}


class TestFactorySettings(unittest.TestCase):
    def setUp(self) -> None:
        BASE_ENV["GITHUB_APP_PRIVATE_KEY_PATH"] = KEY_PATH

    def test_rejects_two_claude_credentials(self) -> None:
        with self.assertRaises(RuntimeError):
            EnvCredentials(anthropic_api_key="a", claude_code_oauth_token="oat-token")

    def test_confirm_sensitive_files_defaults_to_true(self) -> None:
        self.assertTrue(SETTINGS.confirm_sensitive_files)
        with mock.patch.dict(os.environ, BASE_ENV, clear=True):
            self.assertTrue(FactorySettings.from_env().confirm_sensitive_files)

    def test_confirm_sensitive_files_from_env(self) -> None:
        cases = {"false": False, "FALSE": False, "0": False, "no": False, " off ": False,
                 "true": True, "1": True, "Yes": True, "on": True}
        for value, expected in cases.items():
            env = {**BASE_ENV, "FACTORY_CONFIRM_SENSITIVE_FILES": value}
            with self.subTest(value=value), mock.patch.dict(os.environ, env, clear=True):
                self.assertIs(FactorySettings.from_env().confirm_sensitive_files, expected)

    def test_confirm_sensitive_files_invalid_fails_at_startup(self) -> None:
        for value in ("talvez", ""):
            env = {**BASE_ENV, "FACTORY_CONFIRM_SENSITIVE_FILES": value}
            with self.subTest(value=value), mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(RuntimeError) as ctx:
                    FactorySettings.from_env()
                self.assertIn("FACTORY_CONFIRM_SENSITIVE_FILES", str(ctx.exception))

    def test_from_env_requires_linear_api_key(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
        }
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                FactorySettings.from_env()
        with mock.patch.dict(os.environ, {**env, "LINEAR_API_KEY": "lin-key"}, clear=True):
            self.assertEqual(FactorySettings.from_env().linear_api_key, "lin-key")

    def test_from_env_reads_app_private_key_file(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            settings = FactorySettings.from_env()
        self.assertEqual(settings.github_app_id, "123")
        self.assertTrue(settings.github_app_private_key.startswith("-----BEGIN"))
        self.assertNotIn(settings.github_app_private_key, repr(settings))
        self.assertNotIn("BEGIN", repr(settings))

    def test_from_env_requires_app_id(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(RuntimeError, "GITHUB_APP_ID não definida"):
                FactorySettings.from_env()

    def test_from_env_missing_key_file(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": os.path.join(_key_dir.name, "nao-existe.pem"),
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(RuntimeError, "GITHUB_APP_PRIVATE_KEY_PATH"):
                FactorySettings.from_env()

    def test_from_env_no_longer_needs_github_token(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertFalse(hasattr(FactorySettings.from_env(), "github_token"))

    def test_from_env_without_target_repo_and_test_command(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            settings = FactorySettings.from_env()
        self.assertFalse(hasattr(settings, "target_repo"))
        self.assertFalse(hasattr(settings, "test_command"))

    def test_token_usage_db_default_and_env(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(FactorySettings.from_env().token_usage_db, "token_usage.db")
        with mock.patch.dict(os.environ, {**env, "TOKEN_USAGE_DB": "/data/t.db"}, clear=True):
            self.assertEqual(FactorySettings.from_env().token_usage_db, "/data/t.db")

    def test_alert_email_optional(self) -> None:
        env = {
            "E2B_API_KEY": "e2b-key",
            "ANTHROPIC_API_KEY": "anthropic-key",
            "GITHUB_APP_ID": "123",
            "GITHUB_APP_PRIVATE_KEY_PATH": KEY_PATH,
            "LINEAR_API_KEY": "lin-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(FactorySettings.from_env().alert_email)
        smtp = {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_USERNAME": "bot@example.com",
            "SMTP_PASSWORD": "pw",
            "ALERT_EMAIL_TO": "dev@example.com",
        }
        with mock.patch.dict(os.environ, {**env, **smtp}, clear=True):
            alert_email = FactorySettings.from_env().alert_email
            assert alert_email is not None
            self.assertEqual(alert_email.host, "smtp.example.com")


class TestBuildPlanPrompt(unittest.TestCase):
    def test_includes_issue_fields(self) -> None:
        prompt = build_plan_prompt(ISSUE)
        self.assertIn("ENG-12", prompt)
        self.assertIn("Adicionar login", prompt)
        self.assertIn("Login com e-mail e senha.", prompt)
        self.assertIn(ISSUE.url, prompt)

    def test_missing_description(self) -> None:
        issue = PlanIssueInput("issue-1", "ENG-12", "Título", None, None)
        self.assertIn("sem descrição", build_plan_prompt(issue))

    def test_prompt_uses_skill_and_path(self) -> None:
        prompt = build_plan_prompt(ISSUE)
        self.assertIn("writing-plans", prompt)
        self.assertIn("docs/superpowers/plans/ENG-12.md", prompt)

    def test_plan_prompt_asks_for_split_section_over_limits(self) -> None:
        prompt = build_plan_prompt(ISSUE, limits=SplitLimits(8, 20))
        self.assertIn("## Divisão proposta", prompt)
        self.assertIn("8 tarefas", prompt)
        self.assertIn("20 arquivos", prompt)
        self.assertIn("Tarefas: 1, 2", prompt)

    def test_plan_prompt_without_limits_has_no_split_section(self) -> None:
        self.assertNotIn("Divisão proposta", build_plan_prompt(ISSUE))

    def test_plan_prompt_mentions_only_active_limit(self) -> None:
        prompt = build_plan_prompt(ISSUE, limits=SplitLimits(0, 20))
        self.assertIn("20 arquivos", prompt)
        self.assertNotIn("0 tarefas", prompt)


class TestBuildImplementPrompt(unittest.TestCase):
    def test_implement_prompt(self) -> None:
        prompt = build_implement_prompt(ISSUE, "python -m pytest", skills_dir="/skills")
        self.assertIn("ENG-12", prompt)
        self.assertIn("Adicionar login", prompt)
        self.assertIn("Login com e-mail e senha.", prompt)
        self.assertIn("docs/superpowers/plans/ENG-12.md", prompt)
        self.assertIn("python -m pytest", prompt)
        self.assertIn("push", prompt)

    def test_missing_description(self) -> None:
        issue = PlanIssueInput("issue-1", "ENG-12", "Título", None, None)
        self.assertIn("sem descrição", build_implement_prompt(issue, "make test", skills_dir="/skills"))

    def test_implement_prompt_with_clarifications(self) -> None:
        prompt = build_implement_prompt(
            ISSUE,
            "make test",
            (Clarification("Sessão bloqueada", "liberei o arquivo"),),
            skills_dir="/skills",
        )
        self.assertIn("Decisões da pessoa", prompt)
        self.assertIn("liberei o arquivo", prompt)
        self.assertNotIn("Decisões da pessoa", build_implement_prompt(ISSUE, "make test", skills_dir="/skills"))


class TestResumeNote(unittest.TestCase):
    def test_implement_prompt_has_resume_note(self) -> None:
        self.assertIn(RESUME_NOTE, build_implement_prompt(ISSUE, "pytest", skills_dir="/skills"))

    def test_fix_prompt_has_resume_note(self) -> None:
        request = FixRequest("sbx-1", ISSUE, "análise", "plano", TARGET)
        self.assertIn(RESUME_NOTE, build_fix_prompt(request, "pytest", skills_dir="/skills"))

    def test_analyze_prompt_mentions_wip_commits(self) -> None:
        request = AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
        self.assertIn("wip: ...", build_analyze_prompt(request, "pytest"))


class TestFixPrompts(unittest.TestCase):
    def test_analyze_prompt(self) -> None:
        request = AnalyzeRequest(
            "sbx-1", ISSUE, test_output="FAILED test_login", target=TARGET,
            attempts=(FixAttempt(1, "faltava hash", "FAILED test_hash"),),
            clarifications=(Clarification("Usar bcrypt?", "Sim"),),
        )
        prompt = build_analyze_prompt(request, "python -m pytest")
        for text in ("systematic-debugging", "writing-plans", ANALYSIS_PATH, FIX_PLAN_PATH,
                     QUESTION_PATH, "FAILED test_login", "faltava hash", "FAILED test_hash",
                     "Usar bcrypt?", "Sim", "python -m pytest", "docs/superpowers/plans/ENG-12.md"):
            self.assertIn(text, prompt)
        self.assertIn("apagar, pular ou afrouxar testes", prompt)
        self.assertIn("somente leitura", prompt)
        self.assertIn("/tmp/cache", prompt)

    def test_analyze_prompt_shows_session_diagnosis(self) -> None:
        attempt = FixAttempt(
            1, "faltava hash", "FAILED test_hash", summary="não consegui editar",
            denied=(Denial("Edit", ".claude/commands/x.md"), Denial("Bash", None)),
            changed=False,
        )
        prompt = build_analyze_prompt(
            AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET, attempts=(attempt,)), "make test"
        )
        for text in ("não consegui editar", "`Edit` em `.claude/commands/x.md`", "`Bash`",
                     "não mudou nenhum arquivo"):
            self.assertIn(text, prompt)

    def test_analyze_prompt_omits_empty_diagnosis(self) -> None:
        attempt = FixAttempt(1, "faltava hash", "FAILED test_hash")
        prompt = build_analyze_prompt(
            AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET, attempts=(attempt,)), "make test"
        )
        self.assertNotIn("negad", prompt)
        self.assertNotIn("não mudou nenhum arquivo", prompt)

    def test_analyze_prompt_omits_empty_sections(self) -> None:
        prompt = build_analyze_prompt(AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET), "make test")
        self.assertNotIn("Tentativas anteriores", prompt)
        self.assertNotIn("Decisões da pessoa", prompt)

    def test_fix_prompt(self) -> None:
        prompt = build_fix_prompt(
            FixRequest("sbx-1", ISSUE, "análise", "plano", TARGET,
                       (Clarification("Usar bcrypt?", "Sim"),)), "python -m pytest",
            skills_dir="/skills")
        for text in (FIX_PLAN_PATH, ANALYSIS_PATH, "python -m pytest", "git push",
                     "Usar bcrypt?", "apagar, pular ou afrouxar testes"):
            self.assertIn(text, prompt)


    def test_fix_prompt_forbids_changing_factory_toml(self) -> None:
        prompt = build_fix_prompt(
            FixRequest("sbx-1", ISSUE, "análise", "plano", TARGET), "python -m pytest",
            skills_dir="/skills",
        )
        self.assertIn("`.factory.toml`", prompt)
        self.assertNotIn("TEST_COMMAND", prompt)


class TestSelfReviewSection(unittest.TestCase):
    def section(self) -> str:
        return _self_review_section("/skills", "<base>", "<requisitos>", "make test")

    def test_self_review_section_uses_lens_template_without_subagent(self) -> None:
        text = self.section()
        self.assertIn("## Autoreview", text)
        self.assertIn("/skills/requesting-code-review/code-reviewer.md", text)
        self.assertIn("sem despachar subagente", text)
        self.assertIn("BASE_SHA: <base>", text)
        self.assertIn("PLAN_OR_REQUIREMENTS: <requisitos>", text)
        self.assertIn("make test", text)
        for line in SECURITY_CHECKLIST.splitlines():
            self.assertIn(line, text)

    def test_self_review_section_rules(self) -> None:
        text = self.section()
        self.assertIn("uma passada só", text)
        self.assertIn("Critical ou Important", text)
        self.assertIn("Minor ficam como estão", text)
        self.assertIn(_NO_TEST_TAMPERING, text)
        self.assertIn('seção "Autoreview"', text)
        self.assertIn("git diff BASE_SHA..HEAD", text)
        self.assertIn('O "somente leitura" do template vale só para a review; depois dela, corrija.', text)


class TestSelfReviewPrompts(unittest.TestCase):
    def implement(self) -> str:
        return build_implement_prompt(ISSUE, "make test", skills_dir="/skills")

    def fix(self) -> str:
        return build_fix_prompt(
            FixRequest("sbx-1", ISSUE, "análise", "plano", TARGET), "make test", skills_dir="/skills"
        )

    def test_both_prompts_have_self_review_before_issue(self) -> None:
        for prompt in (self.implement(), self.fix()):
            self.assertIn("/skills/requesting-code-review/code-reviewer.md", prompt)
            self.assertLess(prompt.index("## Autoreview"), prompt.index("## Issue ENG-12"))

    def test_implement_prompt_self_review_base_is_plan_commit(self) -> None:
        prompt = self.implement()
        self.assertIn(
            "git log --diff-filter=A --format=%H -1 -- docs/superpowers/plans/ENG-12.md", prompt
        )
        self.assertIn("Não edite o plano", prompt)
        self.assertIn("PLAN_OR_REQUIREMENTS: o plano em `docs/superpowers/plans/ENG-12.md`", prompt)

    def test_fix_prompt_self_review_base_is_head_before_fix(self) -> None:
        prompt = self.fix()
        self.assertIn("git rev-parse HEAD", prompt)
        self.assertIn(f"PLAN_OR_REQUIREMENTS: o plano de correção em `{FIX_PLAN_PATH}`", prompt)


class TestPermissionModes(unittest.TestCase):
    """Sessões que escrevem código rodam em bypass (podem editar `.claude/`); as demais mantêm
    a lista restrita de ferramentas."""

    def test_writing_sessions_use_bypass(self) -> None:
        provider = ClaudeCodeProvider({}, REPO_DIR)
        for cmd in (
            provider.command(IMPLEMENT_PROMPT_PATH, IMPLEMENT_ACCESS),
            provider.command(FIX_PROMPT_PATH, FIX_ACCESS),
            provider.command("/home/user/review-fix-prompt.md", REVIEW_FIX_ACCESS),
            provider.command(CONFLICT_PROMPT_PATH, CONFLICTS_ACCESS),
        ):
            with self.subTest(cmd=cmd):
                self.assertIn("--permission-mode bypassPermissions", cmd)
                self.assertNotIn("--allowedTools", cmd)

    def test_other_sessions_keep_allowed_tools(self) -> None:
        provider = ClaudeCodeProvider({}, REPO_DIR)
        commands = (
            provider.command("/home/user/prompt.md", plan_access("ENG-12")),
            provider.command(ANALYZE_PROMPT_PATH, ANALYZE_ACCESS),
            provider.command("/home/user/p.md", LENS_CORRECTNESS_ACCESS),
        )
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertIn("--allowedTools", cmd)
                self.assertNotIn("bypassPermissions", cmd)
                self.assertNotIn("--permission-mode", cmd)

    def test_writing_prompts_protect_claude_settings(self) -> None:
        prompts = (
            build_implement_prompt(ISSUE, "make test", skills_dir="/skills"),
            build_fix_prompt(
                FixRequest("sbx-1", ISSUE, "a", "p", TARGET), "make test", skills_dir="/skills"
            ),
            build_resolve_conflicts_prompt(
                ResolveConflictsRequest("sbx-1", ISSUE, TARGET, "main"), ("a.py",)
            ),
        )
        for prompt in prompts:
            with self.subTest(prompt=prompt[:40]):
                self.assertIn("`.claude/settings*.json`", prompt)
                self.assertIn("hooks", prompt)


class TestProviderSelection(unittest.TestCase):
    def test_analyze_prompt_names_repo_dir(self) -> None:
        request = AnalyzeRequest("sbx-1", ISSUE, test_output="x", target=TARGET)
        self.assertIn("/home/user/repo", build_analyze_prompt(request, "make test"))

    def test_write_prompts_protect_codex_config(self) -> None:
        prompts = (
            build_implement_prompt(ISSUE, "make test", skills_dir="/skills"),
            build_fix_prompt(
                FixRequest("sbx-1", ISSUE, "a", "p", TARGET), "make test", skills_dir="/skills"
            ),
            build_resolve_conflicts_prompt(
                ResolveConflictsRequest("sbx-1", ISSUE, TARGET, "main"), ("a.py",)
            ),
        )
        for prompt in prompts:
            self.assertIn("`.codex/`", prompt)


class TestWorkerCredentialWarning(unittest.TestCase):
    def warnings(self, registry: Any) -> list[str]:
        logger = logging.getLogger("test-worker")
        with self.assertLogs(logger, level="WARNING") as logs:
            logger.warning("marcador")
            warn_missing_credential(registry, logger)
        return logs.output[1:]

    def test_no_warning_with_credential(self) -> None:
        self.assertEqual(self.warnings(registry_for(SETTINGS)), [])

    def test_warns_without_credential_never_logging_values(self) -> None:
        settings = replace(SETTINGS, credentials=EnvCredentials(codex_api_key="ck-secret"))
        (line,) = self.warnings(registry_for(settings))
        self.assertIn("claude", line)
        self.assertNotIn("ck-secret", line)

    def test_warns_when_master_key_missing(self) -> None:
        settings = replace(SETTINGS, credentials=EnvCredentials(), credentials_key=TEST_KEY)
        registry_with_key = registry_for(settings)
        registry_with_key.set_credential("claude", CredentialKind.API_KEY, "sk-secret")
        store = ProviderStore(registry_with_key.store._path, None)
        registry = ProviderRegistry(EnvCredentials(), store, REPO_DIR, "m")
        (line,) = self.warnings(registry)
        self.assertNotIn("sk-secret", line)


class TestWorkerSessionModels(unittest.TestCase):
    def logs(self, registry: Any) -> list[str]:
        logger = logging.getLogger("test-worker-models")
        with self.assertLogs(logger, level="INFO") as logs:
            log_session_models(registry, logger)
        return logs.output

    def test_default_models_no_warning(self) -> None:
        (line,) = self.logs(registry_for(SETTINGS))
        self.assertIn("claude padrão do Claude Code; codex padrão gpt-6.2-sol", line)

    def test_warns_unpriced_codex_models(self) -> None:
        registry = registry_for(SETTINGS)
        registry.claude_models = {SessionKind.TRIAGE: "claude-sonnet-5-5"}
        registry.codex_models = {SessionKind.TRIAGE: "gpt-mini"}
        info, warning = self.logs(registry)
        self.assertIn("claude triage=claude-sonnet-5-5; codex padrão gpt-6.2-sol, triage=gpt-mini", info)
        self.assertTrue(warning.startswith("WARNING"))
        self.assertIn("sem preço (custo fica vazio): gpt-mini", warning)


class TestParseSessionResult(unittest.TestCase):
    def test_denial_with_success_subtype(self) -> None:
        result = parse_session_result(stream(INIT_EVENT, DENIED_RESULT_EVENT), REPO_DIR)
        self.assertEqual(result.denied, (Denial("Edit", ".claude/commands/research-week.md"),))
        self.assertTrue(result.permission_denied)
        self.assertIn("notes.md", result.summary)

    def test_no_denial(self) -> None:
        result = parse_session_result(stream(BYPASS_RESULT_EVENT), REPO_DIR)
        self.assertEqual(result, SessionResult("Both files now have `OLD` replaced with `NEW`."))
        self.assertFalse(result.permission_denied)

    def test_denial_without_path(self) -> None:
        event = {
            **BYPASS_RESULT_EVENT,
            "permission_denials": [
                {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "rm -rf /"}},
                {"tool_name": "WebFetch", "tool_use_id": "t2"},
            ],
        }
        result = parse_session_result(stream(event), REPO_DIR)
        self.assertEqual(result.denied, (Denial("Bash", None), Denial("WebFetch", None)))

    def test_repeated_denials_are_deduplicated(self) -> None:
        denial = DENIED_RESULT_EVENT["permission_denials"][0]
        event = {
            **DENIED_RESULT_EVENT,
            "permission_denials": [denial, {**denial, "tool_use_id": "outro"}],
        }
        self.assertEqual(len(parse_session_result(stream(event), REPO_DIR).denied), 1)

    def test_path_outside_repo_is_kept_absolute(self) -> None:
        denial = {"tool_name": "Write", "tool_input": {"file_path": "/etc/passwd"}}
        event = {**BYPASS_RESULT_EVENT, "permission_denials": [denial]}
        self.assertEqual(parse_session_result(stream(event), REPO_DIR).denied, (Denial("Write", "/etc/passwd"),))

    def test_summary_is_capped_and_redacted(self) -> None:
        secret = "ghs_" + "a" * 36
        text = f"token {secret} sk-ant-oat01-{'b' * 40} lin_api_{'c' * 40} " + "x" * 10000
        result = parse_session_result(stream({**BYPASS_RESULT_EVENT, "result": text}), REPO_DIR)
        self.assertLessEqual(len(result.summary), SESSION_SUMMARY_CAP)
        self.assertNotIn(secret, result.summary)
        self.assertNotIn("sk-ant-oat01-b", result.summary)
        self.assertNotIn("lin_api_c", result.summary)
        self.assertIn("[redigido]", result.summary)

    def test_error_subtype_raises(self) -> None:
        with self.assertRaises(ApplicationError):
            parse_session_result(stream({"type": "result", "subtype": "error_max_turns"}), REPO_DIR)

    def test_missing_result_raises(self) -> None:
        with self.assertRaises(ApplicationError):
            parse_session_result(stream(INIT_EVENT), REPO_DIR)


class TestPlanPath(unittest.TestCase):
    def test_plan_path(self) -> None:
        self.assertEqual(plan_path("ENG-12"), "docs/superpowers/plans/ENG-12.md")

    def test_plan_path_rejects_unsafe_identifier(self) -> None:
        for bad in ["ENG-12; rm -rf /", "../ENG-12", "ENG", ""]:
            with self.subTest(bad=bad), self.assertRaises(ApplicationError) as ctx:
                plan_path(bad)
            self.assertTrue(ctx.exception.non_retryable)


AUTHED_URL = '"https://x-access-token:$GITHUB_TOKEN@github.com/acme/app.git"'


class FakeProvider(ClaudeCodeProvider):
    """Provedor com os ganchos de fim de sessão instrumentados."""

    def __init__(self) -> None:
        super().__init__({"ANTHROPIC_API_KEY": "k"}, REPO_DIR)
        self.calls: list[str] = []
        self.finish_log = ""
        self.limit_error: Exception | None = None
        self.limit_args: list[tuple[str, str]] = []
        self.out_path: str | None = None
        self.fed: list[str] = []
        self.on_finish: Callable[[], None] | None = None

    async def prepare_sandbox(self, sandbox: Any) -> None:
        self.calls.append("prepare")

    async def finish_session(self, sandbox: Any, meter: Any) -> str:
        self.calls.append("finish")
        if self.on_finish is not None:
            self.on_finish()
        return self.finish_log

    def check_usage_limit(self, stdout: str, log: str) -> None:
        self.calls.append("limit")
        self.limit_args.append((stdout, log))
        if self.limit_error:
            raise self.limit_error

    def output_path(self, editable_file: str) -> str:
        return self.out_path or editable_file

    def token_meter(self, kind: SessionKind) -> Any:
        meter = super().token_meter(kind)
        original = meter.feed

        def feed(chunk: str) -> None:
            self.fed.append(chunk)
            original(chunk)

        meter.feed = feed  # type: ignore[method-assign]
        return meter


class TestProviderHooks(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeSandbox.reset()
        self.provider = FakeProvider()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = TokenStore(os.path.join(tmp.name, "tokens.db"))
        self.limits = ProviderLimitStore(os.path.join(tmp.name, "tokens.db"))
        self.activities = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, provider=self.provider
        )
        env = ActivityEnvironment()
        env.info = replace(env.info, workflow_id="implement-issue-abc")
        self.env = env

    def implement(self) -> Awaitable[Any]:
        return self.env.run(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )

    async def test_run_session_feeds_finish_log_to_meter_and_watcher(self) -> None:
        notifier = FakeNotifier()
        self.activities.usage_notifier = notifier  # type: ignore[assignment]
        self.provider.finish_log = '{"x":1}\n'
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.implement()
        self.assertEqual(self.provider.fed, [stream(RESULT_EVENT_OK), '\n{"x":1}\n'])
        self.assertEqual(self.provider.calls, ["prepare", "finish", "limit"])

    async def test_run_session_command_exit_still_records_and_reraises(self) -> None:
        self.provider.finish_log = "log final"
        self.activities.token_store = self.store
        FakeSandbox.instance.commands.fail = {"claude -p": ("saida", "erro", 1)}
        with mock.patch.object(self.store, "record") as record:
            with self.assertRaises(CommandExitException) as caught:
                await self.implement()
        self.assertEqual(self.provider.calls, ["prepare", "finish", "limit"])
        self.assertEqual(self.provider.limit_args, [("saida", "log final")])
        record.assert_not_called()  # sem uso medido (meter vazio): nada a gravar
        self.assertEqual(caught.exception.stdout, "saida")

    async def test_command_exit_records_once_when_usage_exists(self) -> None:
        self.activities.token_store = self.store
        self.provider.finish_log = stream(INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK)
        FakeSandbox.instance.commands.fail = {"claude -p": ("", "erro", 1)}
        with mock.patch.object(self.store, "record") as record:
            with self.assertRaises(CommandExitException):
                await self.implement()
        record.assert_called_once()

    async def test_usage_limit_raised_after_recording(self) -> None:
        self.activities.token_store = self.store
        self.provider.limit_error = usage_limit_error(
            "codex", 1796241185, "limite", reason=LimitReason.FIVE_HOUR
        )
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK)
        with self.assertRaises(ApplicationError) as caught:
            await self.implement()
        self.assertEqual(caught.exception.type, "ProviderUsageLimit")
        self.assertTrue(caught.exception.non_retryable)
        self.assertEqual(
            self.store.issue_usage("abc").stages["implement"].tokens, TokenCounts(4, 175, 40261, 37118)
        )

    def active_limit(self) -> ProviderLimit | None:
        return self.limits.active(self.provider.name, datetime.now(UTC))

    async def test_usage_limit_is_recorded_for_the_session_provider(self) -> None:
        self.activities.limit_store = self.limits
        reset = int(time.time()) + 3600
        self.provider.limit_error = usage_limit_error("x", reset, "limite", reason=LimitReason.SEVEN_DAY)
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        with self.assertRaises(ApplicationError) as caught:
            await self.implement()
        self.assertIs(caught.exception, self.provider.limit_error)
        limit = self.active_limit()
        assert limit is not None
        self.assertEqual((limit.provider, limit.reason, limit.resets_at), ("claude", LimitReason.SEVEN_DAY, reset))
        self.assertIsNone(self.limits.active("x", datetime.now(UTC)))

    async def test_implausible_reset_is_recorded_without_reset(self) -> None:  # Review Focus 4
        self.activities.limit_store = self.limits
        for resets_at in (int(time.time() * 1000), int(time.time()) - 60):
            with self.subTest(resets_at=resets_at):
                self.provider.limit_error = usage_limit_error(
                    "claude", resets_at, "l", reason=LimitReason.FIVE_HOUR
                )
                FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
                with self.assertRaises(ApplicationError):
                    await self.implement()
                limit = self.active_limit()
                assert limit is not None
                self.assertIsNone(limit.resets_at)

    async def test_successful_session_clears_previous_limit(self) -> None:
        self.activities.limit_store = self.limits
        self.limits.record(
            ProviderLimit(self.provider.name, LimitReason.API_CREDIT, None, datetime.now(UTC) - timedelta(minutes=5))
        )
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.implement()
        self.assertIsNone(self.active_limit())

    async def test_failed_session_does_not_clear_limit(self) -> None:
        self.activities.limit_store = self.limits
        self.limits.record(
            ProviderLimit(self.provider.name, LimitReason.API_CREDIT, None, datetime.now(UTC) - timedelta(minutes=5))
        )
        FakeSandbox.instance.commands.fail = {"claude -p": ("saida", "erro", 1)}
        with self.assertRaises(CommandExitException):
            await self.implement()
        self.assertIsNotNone(self.active_limit())

    async def test_limit_detected_during_session_survives_its_success(self) -> None:  # Review Focus 3
        self.activities.limit_store = self.limits
        # Outra sessão, em paralelo, bate o limite enquanto esta roda.
        self.provider.on_finish = lambda: self.limits.record(
            ProviderLimit(self.provider.name, LimitReason.API_CREDIT, None, datetime.now(UTC))
        )
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.implement()
        self.assertIsNotNone(self.active_limit())

    async def test_store_failure_keeps_usage_limit_and_success(self) -> None:  # Review Focus 5
        self.activities.limit_store = self.limits
        self.provider.limit_error = usage_limit_error("claude", None, "l", reason=LimitReason.API_CREDIT)
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        with mock.patch.object(self.limits, "record", side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaises(ApplicationError) as caught:
                await self.implement()
        self.assertIs(caught.exception, self.provider.limit_error)
        self.provider.limit_error = None
        with mock.patch.object(self.limits, "clear", side_effect=sqlite3.OperationalError("locked")):
            result = await self.implement()
        self.assertIsNotNone(result)

    async def test_availability_with_fixed_provider_blocks_the_failed_one(self) -> None:
        reset = int(time.time()) + 3600
        result = await self.env.run(
            self.activities.provider_availability,
            ProviderAvailabilityRequest("claude", "five_hour", reset),
        )
        self.assertEqual(result, ProviderAvailability(None, None, reset, False, ("claude",)))

    async def test_without_limit_store_nothing_is_recorded(self) -> None:
        self.provider.limit_error = usage_limit_error("claude", None, "l", reason=LimitReason.API_CREDIT)
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        with self.assertRaises(ApplicationError):
            await self.implement()
        self.assertIsNone(self.active_limit())

    async def test_unknown_model_failure_is_not_usage_limit(self) -> None:  # Review Focus 1
        self.activities = SandboxActivities(
            SETTINGS,
            tokens,
            sandbox_cls=FakeSandbox,
            provider=ClaudeCodeProvider(
                {"ANTHROPIC_API_KEY": "k"},
                REPO_DIR,
                {SessionKind.IMPLEMENT: "claude-sonet-inexistente"},
            ),
            token_store=self.store,
            limit_store=self.limits,
        )
        bad_model = stream(MODEL_NOT_FOUND_ASSISTANT_EVENT, MODEL_NOT_FOUND_RESULT_EVENT)
        FakeSandbox.instance.commands.fail = {"claude -p": (bad_model, "", 1)}
        with self.assertRaises(CommandExitException):
            await self.implement()
        (run,) = [r for r in FakeSandbox.instance.commands.runs if "claude -p" in r["cmd"]]
        self.assertIn("--model claude-sonet-inexistente", run["cmd"])
        self.assertIsNone(self.limits.active("claude", datetime.now(UTC)))

    async def test_claude_limit_with_nonzero_exit_raises_usage_limit(self) -> None:
        self.activities = SandboxActivities(
            SETTINGS,
            tokens,
            sandbox_cls=FakeSandbox,
            provider=ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, REPO_DIR),
            token_store=self.store,
            limit_store=self.limits,
        )
        limit_stream = stream(
            INIT_EVENT, ASSISTANT_EVENT, USAGE_LIMIT_REJECTED_EVENT, USAGE_LIMIT_RESULT_EVENT
        )
        FakeSandbox.instance.commands.fail = {"claude -p": (limit_stream, "", 1)}
        with mock.patch.object(self.store, "record") as record:
            with self.assertRaises(ApplicationError) as caught:
                await self.implement()
        self.assertEqual(caught.exception.type, "ProviderUsageLimit")
        self.assertEqual(
            caught.exception.details[0], {"provider": "claude", "resets_at": 1795065000, "reason": "five_hour"}
        )
        record.assert_called_once()
        # resets_at da fixture já passou: gravado sem reset, ativo até uma sessão sem limite.
        limit = self.limits.active("claude", datetime.now(UTC))
        assert limit is not None
        self.assertEqual(limit.reason, LimitReason.FIVE_HOUR)

    async def test_prepare_sandbox_runs_under_heartbeat(self) -> None:
        beats: list[Any] = []
        self.env.on_heartbeat = lambda *details: beats.append(details)

        async def slow_prepare(sandbox: Any) -> None:
            await asyncio.sleep(0.05)
            self.provider.calls.append("prepare")

        self.provider.prepare_sandbox = slow_prepare  # type: ignore[method-assign]
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        with mock.patch("software_factory.orchestration.activities.HEARTBEAT_INTERVAL_S", 0.01):
            await self.implement()
        self.assertGreaterEqual(len(beats), 3)

    async def test_prepare_sandbox_heartbeats_before_provider_runs(self) -> None:
        beats: list[Any] = []
        self.env.on_heartbeat = lambda *details: beats.append(details)
        seen: list[int] = []

        async def prepare(sandbox: Any) -> None:
            await asyncio.sleep(0)  # deixa o keep-alive dar o primeiro heartbeat
            seen.append(len(beats))

        self.provider.prepare_sandbox = prepare  # type: ignore[method-assign]
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.implement()
        self.assertGreaterEqual(seen[0], 1)

    async def test_implement_plan_and_resolve_conflicts_prepare_sandbox(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.implement()
        self.assertEqual(self.provider.calls.count("prepare"), 1)
        self.provider.calls.clear()
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        FakeSandbox.instance.commands.responses = {"--diff-filter=U": "a.py\n"}
        await self.env.run(
            self.activities.resolve_conflicts,
            ResolveConflictsRequest("sbx-1", ISSUE, TARGET, "main"),
        )
        self.assertEqual(self.provider.calls.count("prepare"), 1)

    async def test_generate_plan_with_output_outside_repo_copies_into_repo(self) -> None:
        out = "/home/user/plan-out/ENG-12.md"
        self.provider.out_path = out
        files = FakeSandbox.instance.files

        def on_run(cmd: str) -> None:
            if "claude -p" in cmd:
                files.written[out] = "# Plano fora"

        FakeSandbox.instance.commands.on_run = on_run
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        plan = await self.env.run(
            self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
        )
        self.assertEqual(plan, "# Plano fora")
        self.assertEqual(files.written[PLAN_FILE], "# Plano fora")
        prompt = files.written["/home/user/prompt.md"]
        self.assertIn(out, prompt)
        self.assertIn("/home/user/repo", prompt)
        self.assertTrue(
            any("mkdir -p" in r["cmd"] and "/home/user/plan-out" in r["cmd"]
                for r in FakeSandbox.instance.commands.runs)
        )


TOOL_EVENT = {
    "type": "assistant",
    "message": {
        "id": "msg_tool",
        "usage": {"input_tokens": 1, "output_tokens": 2},
        "content": [
            {"type": "tool_use", "id": "tu_1", "name": "Read",
             "input": {"file_path": f"{REPO_DIR}/README.md"}},
        ],
    },
}  # fmt: skip


def tool_event(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {**TOOL_EVENT, "message": {**TOOL_EVENT["message"], "content": list(blocks)}}


class TestSessionLogHelpers(unittest.TestCase):
    def test_session_status(self) -> None:
        self.assertEqual(session_status(None), SessionStatus.COMPLETED)
        self.assertEqual(session_status(TimeoutException("t")), SessionStatus.TIMEOUT)
        self.assertEqual(session_status(asyncio.CancelledError()), SessionStatus.INTERRUPTED)
        self.assertEqual(session_status(ValueError("x")), SessionStatus.FAILED)
        self.assertEqual(
            session_status(CommandExitException(stderr="", stdout="", exit_code=1, error=None)),
            SessionStatus.FAILED,
        )

    def test_finish_line(self) -> None:
        usage = SessionUsage(TokenCounts(900, 2800, 200, 5000), 0.0612, "m", True, ())
        cases = [
            (SessionStatus.COMPLETED, usage, None,
             LogEntry(LogLevel.INFO, "Session finished · 6.1K in · 2.8K out · $0.06")),
            (SessionStatus.COMPLETED, None, None, LogEntry(LogLevel.INFO, "Session finished")),
            (SessionStatus.FAILED, replace(usage, cost_usd=None), "boom",
             LogEntry(LogLevel.ERROR, "Session failed · boom · 6.1K in · 2.8K out")),
            (SessionStatus.TIMEOUT, None, None, LogEntry(LogLevel.ERROR, "Session timed out")),
            (SessionStatus.INTERRUPTED, usage, None,
             LogEntry(LogLevel.WARN, "Session interrupted · 6.1K in · 2.8K out · $0.06")),
        ]  # fmt: skip
        for status, use, error, expected in cases:
            with self.subTest(status=status, usage=use):
                self.assertEqual(finish_line(status, use, error), expected)


class TestSessionLog(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeSandbox.reset()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.log_dir = self.tmp / "session-logs"
        db = str(self.tmp / "factory.db")
        self.db = db
        self.token_store = TokenStore(db)
        self.log_store = LogStore(db)
        self.provider: ClaudeCodeProvider = FakeProvider()
        self.activities = self.make()
        env = ActivityEnvironment()
        env.info = replace(env.info, workflow_id="plan-issue-abc")
        self.env = env
        files = FakeSandbox.instance.files

        def on_run(cmd: str) -> None:
            if "claude -p" in cmd:
                files.written[PLAN_FILE] = "# Plano"

        FakeSandbox.instance.commands.on_run = on_run

    def make(self, log_dir: str | None = "default", log_store: Any = "default") -> SandboxActivities:
        return SandboxActivities(
            replace(SETTINGS, log_dir=str(self.log_dir) if log_dir == "default" else log_dir),
            tokens,
            sandbox_cls=FakeSandbox,
            provider=self.provider,
            token_store=self.token_store,
            log_store=self.log_store if log_store == "default" else log_store,
        )

    def plan(self) -> Awaitable[str]:
        return self.env.run(
            self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
        )

    def query(self, sql: str) -> list[sqlite3.Row]:
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        return conn.execute(sql).fetchall()

    def only_row(self) -> sqlite3.Row:
        (row,) = self.query("SELECT * FROM session_logs")
        return row

    @staticmethod
    def read_gz(path: str) -> str:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return f.read()

    def log_lines(self, row: sqlite3.Row) -> list[dict[str, str]]:
        self.assertTrue(row["log_path"].endswith(".jsonl.gz"))
        return [json.loads(line) for line in self.read_gz(row["log_path"]).splitlines()]

    async def test_session_log_written_and_linked_to_session_record(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, TOOL_EVENT, RESULT_EVENT_OK)
        self.assertEqual(await self.plan(), "# Plano")
        row = self.only_row()
        self.assertEqual(
            (row["status"], row["session_kind"], row["provider"], row["issue_id"], row["stage"]),
            ("completed", "plan", "claude", "abc", "plan"),
        )
        self.assertTrue(row["raw_path"].endswith(".raw.jsonl.gz"))
        self.assertIsNone(row["error"])
        (session,) = self.query("SELECT key FROM sessions")
        self.assertEqual(session["key"], row["session_key"])
        self.assertIn(row["session_key"], row["log_path"])
        lines = self.log_lines(row)
        self.assertEqual(lines[0]["text"], "Session started · claude")
        self.assertIn({"level": "INFO", "text": "Read README.md"}, [
            {"level": line["level"], "text": line["text"]} for line in lines
        ])  # fmt: skip
        self.assertEqual(
            (lines[-1]["level"], lines[-1]["text"]),
            ("INFO", "Session finished · 77.4K in · 175 out · $0.33"),
        )
        self.assertFalse(list(self.log_dir.glob("*/*.jsonl")))  # só os .gz ficam

    async def test_session_log_live_before_finish(self) -> None:
        paused, release = asyncio.Event(), asyncio.Event()
        commands = FakeSandbox.instance.commands

        async def hook(cmd: str) -> None:
            if "claude -p" in cmd:
                commands.runs[-1]["on_stdout"](stream(INIT_EVENT, TOOL_EVENT))
                paused.set()
                await release.wait()

        commands.hook = hook
        commands.stdout = stream(RESULT_EVENT_OK)
        task = asyncio.create_task(self.plan())
        await asyncio.wait_for(paused.wait(), timeout=1)
        try:
            (live,) = [p for p in self.log_dir.glob("*/*.jsonl") if ".raw." not in p.name]
            texts = [json.loads(line)["text"] for line in live.read_text().splitlines()]
            self.assertEqual(texts, ["Session started · claude", "Read README.md"])
            self.assertEqual(self.only_row()["status"], "running")
        finally:
            release.set()
            await task
        self.assertEqual(self.only_row()["status"], "completed")

    async def test_session_log_redacts_provider_env_values(self) -> None:
        secret = "sk-ant-oat01-SEGREDO-123456"
        bash = {"type": "tool_use", "id": "tu_2", "name": "Bash",
                "input": {"command": f"echo {secret}"}}  # fmt: skip
        FakeSandbox.instance.commands.stdout = stream(tool_event(bash), RESULT_EVENT_OK)
        with mock.patch.object(
            self.provider, "secret_values", return_value=(secret,)
        ):
            await self.plan()
        row = self.only_row()
        log, raw = self.read_gz(row["log_path"]), self.read_gz(row["raw_path"])
        self.assertIn("Bash echo [redigido]", log)
        self.assertNotIn("SEGREDO", log)
        self.assertIn("[redigido]", raw)
        self.assertNotIn("SEGREDO", raw)

    async def test_failed_session_keeps_log_and_status(self) -> None:
        FakeSandbox.instance.commands.fail = {"claude -p": (stream(INIT_EVENT), "erro", 1)}
        with self.assertRaises(CommandExitException):
            await self.plan()
        row = self.only_row()
        self.assertEqual(row["status"], "failed")
        self.assertIn("code 1", row["error"])
        last = self.log_lines(row)[-1]
        self.assertEqual(last["level"], "ERROR")
        self.assertTrue(last["text"].startswith("Session failed · Command exited with code 1"))

    def raising_command(self, error: BaseException) -> None:
        async def hook(cmd: str) -> None:
            if "claude -p" in cmd:
                raise error

        FakeSandbox.instance.commands.hook = hook

    async def test_timeout_session_status_timeout(self) -> None:
        self.raising_command(TimeoutException("deadline"))
        with self.assertRaises(TimeoutException):
            await self.plan()
        row = self.only_row()
        self.assertEqual(row["status"], "timeout")
        last = self.log_lines(row)[-1]
        self.assertEqual((last["level"], last["text"]), ("ERROR", "Session timed out"))

    async def test_cancelled_session_status_interrupted(self) -> None:
        self.raising_command(asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await self.plan()
        row = self.only_row()
        self.assertEqual(row["status"], "interrupted")
        last = self.log_lines(row)[-1]
        self.assertEqual((last["level"], last["text"]), ("WARN", "Session interrupted"))

    async def test_usage_limit_session_failed(self) -> None:
        self.provider = ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, REPO_DIR)
        self.activities = self.make()
        limit_stream = stream(
            INIT_EVENT, ASSISTANT_EVENT, USAGE_LIMIT_REJECTED_EVENT, USAGE_LIMIT_RESULT_EVENT
        )
        FakeSandbox.instance.commands.fail = {"claude -p": (limit_stream, "", 1)}
        with self.assertRaises(ApplicationError) as caught:
            await self.plan()
        self.assertEqual(caught.exception.type, PROVIDER_USAGE_LIMIT)
        row = self.only_row()
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error"], str(caught.exception)[:300])
        self.assertIn("Usage limit reached", [line["text"] for line in self.log_lines(row)])

    async def test_unwritable_log_dir_does_not_fail_session(self) -> None:
        blocker = self.tmp / "arquivo"
        blocker.write_text("")
        self.activities = self.make(log_dir=str(blocker))
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, TOOL_EVENT, RESULT_EVENT_OK)
        with self.assertLogs("software_factory.orchestration.session_log", "WARNING"):
            self.assertEqual(await self.plan(), "# Plano")
        self.assertEqual(len(self.query("SELECT key FROM sessions")), 1)
        row = self.only_row()
        self.assertEqual(row["status"], "completed")
        self.assertIsNone(row["log_path"])

    async def test_log_store_failure_does_not_fail_session(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, RESULT_EVENT_OK)
        with (
            mock.patch.object(
                self.log_store, "start_session", side_effect=sqlite3.OperationalError("locked")
            ),
            mock.patch.object(
                self.log_store, "finish_session", side_effect=sqlite3.OperationalError("locked")
            ),
            self.assertLogs("temporalio.activity", "WARNING") as logs,
        ):
            self.assertEqual(await self.plan(), "# Plano")
        self.assertEqual(len(logs.records), 2)
        self.assertEqual(len(self.query("SELECT key FROM sessions")), 1)

    async def test_log_disabled_without_log_dir(self) -> None:
        for log_store in (self.log_store, None):
            with self.subTest(log_store=log_store):
                self.activities = self.make(log_dir=None, log_store=log_store)
                FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, RESULT_EVENT_OK)
                self.assertEqual(await self.plan(), "# Plano")
                self.assertFalse(self.log_dir.exists())
                self.assertEqual(self.query("SELECT * FROM session_logs"), [])

    def implement(self) -> Awaitable[Any]:
        return self.env.run(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )

    async def test_codex_home_not_redacted_but_api_key_is(self) -> None:
        api_key = "ck-SEGREDO-123456"
        self.provider = CodexProvider(model="gpt-6.2-sol", repo_dir=REPO_DIR, api_key=api_key)
        self.activities = self.make()
        skill_cmd = f"cat {CODEX_SKILLS_DIR}/systematic-debugging/SKILL.md"
        started = {"type": "item.started",
                   "item": {"type": "command_execution", "command": skill_cmd}}
        echoed = {"type": "item.completed", "item": {"type": "agent_message", "text": f"key {api_key}"}}
        FakeSandbox.instance.commands.responses = {
            "codex exec": stream(started, echoed) + CODEX_SESSION_OK
        }  # fmt: skip
        await self.implement()
        row = self.only_row()
        texts = [line["text"] for line in self.log_lines(row)]
        self.assertEqual(texts[0], "Session started · codex · gpt-6.2-sol")
        self.assertIn(f"Bash {skill_cmd}", texts)
        self.assertIn("key [redigido]", texts)
        raw = self.read_gz(row["raw_path"])
        self.assertIn(CODEX_SKILLS_DIR, raw)
        self.assertNotIn("SEGREDO", raw + "\n".join(texts))
        self.assertEqual(json.loads(row["skills"]), ["systematic-debugging"])

    async def test_session_started_line_with_model(self) -> None:
        self.provider = ClaudeCodeProvider(
            {"ANTHROPIC_API_KEY": "k"}, REPO_DIR, models={SessionKind.PLAN: "claude-opus-x"}
        )
        self.activities = self.make()
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, RESULT_EVENT_OK)
        await self.plan()
        first = self.log_lines(self.only_row())[0]
        self.assertEqual(
            (first["level"], first["text"]), ("INFO", "Session started · claude · claude-opus-x")
        )

    async def test_log_setup_failure_does_not_fail_session(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, TOOL_EVENT, RESULT_EVENT_OK)
        with (
            mock.patch.object(self.provider, "log_formatter", side_effect=RuntimeError("boom")),
            self.assertLogs("temporalio.activity", "WARNING"),
        ):
            self.assertEqual(await self.plan(), "# Plano")
        self.assertEqual(len(self.query("SELECT key FROM sessions")), 1)
        row = self.only_row()
        self.assertEqual(row["status"], "completed")
        self.assertEqual(self.log_lines(row)[-1]["text"].split(" · ")[0], "Session finished")

    async def test_log_close_failure_keeps_original_exception(self) -> None:
        FakeSandbox.instance.commands.fail = {"claude -p": (stream(INIT_EVENT), "erro", 1)}
        with (
            mock.patch.object(SessionLogWriter, "close", side_effect=RuntimeError("disco")),
            self.assertLogs("temporalio.activity", "WARNING"),
        ):
            with self.assertRaises(CommandExitException):
                await self.plan()
        FakeSandbox.instance.commands.fail = {}
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, RESULT_EVENT_OK)
        with (
            mock.patch.object(SessionLogWriter, "close", side_effect=RuntimeError("disco")),
            self.assertLogs("temporalio.activity", "WARNING"),
        ):
            self.assertEqual(await self.plan(), "# Plano")

    async def test_second_cancel_during_finish_still_records_status(self) -> None:
        self.raising_command(asyncio.CancelledError())
        entered, release = threading.Event(), threading.Event()
        original = SessionLogWriter.close

        def slow_close(writer: SessionLogWriter) -> Any:
            entered.set()
            release.wait(5)
            return original(writer)

        with mock.patch.object(SessionLogWriter, "close", slow_close):
            task = asyncio.create_task(self.plan())
            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
            task.cancel()  # segundo cancelamento, com o fim do log em voo
            await asyncio.sleep(0)
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        row = self.only_row()
        self.assertEqual(row["status"], "interrupted")
        self.assertTrue(row["log_path"].endswith(".jsonl.gz"))

    async def test_skills_and_outputs_recorded(self) -> None:
        skill = {"type": "tool_use", "id": "tu_3", "name": "Skill", "input": {"skill": "writing-plans"}}
        write = {"type": "tool_use", "id": "tu_4", "name": "Write",
                 "input": {"file_path": PLAN_FILE, "content": "# Plano"}}  # fmt: skip
        FakeSandbox.instance.commands.stdout = stream(tool_event(skill, write), RESULT_EVENT_OK)
        await self.plan()
        row = self.only_row()
        self.assertEqual(json.loads(row["skills"]), ["writing-plans"])
        self.assertEqual(json.loads(row["outputs"]), ["docs/superpowers/plans/ENG-12.md"])


class TestPlanPromptOutputPath(unittest.TestCase):
    def test_default_unchanged(self) -> None:
        self.assertNotIn("só leitura", build_plan_prompt(ISSUE))

    def test_output_path(self) -> None:
        prompt = build_plan_prompt(ISSUE, output_path="/home/user/o/ENG-12.md")
        self.assertIn("Salve o plano exatamente em `/home/user/o/ENG-12.md`", prompt)
        self.assertIn("`/home/user/repo` (só leitura)", prompt)


class TestSandboxActivities(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeSandbox.reset()
        self.activities = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry_for(SETTINGS)
        )
        self.env = ActivityEnvironment()
        self.heartbeats: list[Any] = []
        self.env.on_heartbeat = lambda *details: self.heartbeats.append(details)

    async def test_create_sandbox(self) -> None:
        sandbox_id = await self.env.run(self.activities.create_sandbox, "issue-1")
        self.assertEqual(sandbox_id, "sbx-1")
        (call,) = FakeSandbox.create_calls
        self.assertEqual(call["template"], "claude")
        self.assertEqual(call["metadata"], {"issue_id": "issue-1"})
        info = self.env.info
        self.assertEqual(
            call["idempotency_key"],
            f"{info.workflow_id}-{info.workflow_run_id}-{info.activity_id}".lower(),
        )
        self.assertEqual(call["api_key"], "e2b-key")

    async def test_create_sandbox_idempotency_key_accepted_by_e2b(self) -> None:
        # IDs reais do Temporal: workflow id do webhook, run id UUID e activity id numérico.
        info = replace(
            self.env.info,
            workflow_id="implement-issue-9b1D2c3e-AAAA",
            workflow_run_id="0193A1B2-C3D4-7E5F-8091-A2B3C4D5E6F7",
            activity_id="12",
        )
        env = ActivityEnvironment()
        env.info = info
        await env.run(self.activities.create_sandbox, "issue-1")
        (call,) = FakeSandbox.create_calls
        self.assertEqual(resolve_idempotency_key(call["idempotency_key"]), call["idempotency_key"])

    async def test_create_sandbox_has_no_credentials(self) -> None:
        await self.env.run(self.activities.create_sandbox, "issue-1")
        (call,) = FakeSandbox.create_calls
        self.assertNotIn("ANTHROPIC_API_KEY", call.get("envs") or {})
        self.assertNotIn("anthropic-key", repr(call))

    async def test_create_sandbox_without_credential_fails_non_retryable(self) -> None:
        settings = replace(SETTINGS, credentials=EnvCredentials())
        activities = SandboxActivities(
            settings, tokens, sandbox_cls=FakeSandbox, registry=registry_for(settings)
        )
        with self.assertRaises(ApplicationError) as caught:
            await self.env.run(activities.create_sandbox, "issue-1")
        self.assertEqual(caught.exception.type, "ProviderNotConfigured")
        self.assertTrue(caught.exception.non_retryable)
        self.assertEqual(FakeSandbox.create_calls, [])

    def session_runs(self, marker: str) -> list[dict[str, Any]]:
        return [r for r in FakeSandbox.instance.commands.runs if marker in r["cmd"]]

    async def test_session_command_gets_credentials(self) -> None:
        self.claude_saves_plan()
        await self.env.run(
            self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
        )
        (run,) = self.session_runs("claude -p")
        self.assertEqual(run["envs"], {"ANTHROPIC_API_KEY": "anthropic-key"})

    async def test_session_command_with_oauth_token(self) -> None:
        settings = replace(SETTINGS, credentials=EnvCredentials(claude_code_oauth_token="oat-token"))
        activities = SandboxActivities(
            settings, tokens, sandbox_cls=FakeSandbox, registry=registry_for(settings)
        )
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        (run,) = self.session_runs("claude -p")
        self.assertEqual(run["envs"], {"CLAUDE_CODE_OAUTH_TOKEN": "oat-token"})

    async def test_run_tests_has_no_credentials(self) -> None:
        await self.env.run(self.activities.run_tests, RunTestsRequest("sbx-1", TARGET))
        (run,) = FakeSandbox.instance.commands.runs
        self.assertFalse(run.get("envs"))

    def codex_registry(self) -> Any:
        settings = replace(SETTINGS, credentials_key=TEST_KEY)
        registry = registry_for(settings)
        registry.set_credential("codex", CredentialKind.API_KEY, "ck")
        return registry

    def respond_both_providers(self) -> None:
        FakeSandbox.instance.commands.responses = {
            "claude -p": stream(INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK),
            "codex exec": CODEX_SESSION_OK,
        }

    async def test_config_change_between_sessions(self) -> None:
        registry = self.codex_registry()
        activities = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry
        )
        self.respond_both_providers()
        await self.env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        self.assertEqual(len(self.session_runs("claude -p")), 1)
        self.assertEqual(self.session_runs("codex exec"), [])
        registry.save_config(ProviderConfig("codex"))
        await self.env.run(
            activities.implement_fix, FixRequest("sbx-1", ISSUE, "a", "p", TARGET)
        )
        self.assertEqual(len(self.session_runs("claude -p")), 1)
        (run,) = self.session_runs("codex exec")
        self.assertEqual(run["envs"]["CODEX_API_KEY"], "ck")
        self.assertNotIn("ANTHROPIC_API_KEY", run["envs"])

    async def test_session_record_uses_session_provider(self) -> None:
        store = self.new_store()
        registry = self.codex_registry()
        registry.save_config(ProviderConfig("codex"))
        self.respond_both_providers()
        activities, env = self.with_store(store, registry=registry)
        await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        self.assertEqual(
            [row[0] for row in conn.execute("SELECT provider FROM sessions")], ["codex"]
        )

    def stored_auth_kinds(self, store: TokenStore) -> list[str | None]:
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        return [row[0] for row in conn.execute("SELECT auth_kind FROM sessions")]

    async def run_claude_session(self, store: TokenStore, provider: ClaudeCodeProvider) -> SessionResult:
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK)
        activities, env = self.with_store(store, provider=provider)
        return await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))

    async def run_codex_session(self, store: TokenStore, provider: CodexProvider) -> None:
        FakeSandbox.instance.commands.responses = {"codex exec": CODEX_SESSION_OK}
        activities, env = self.with_store(store, provider=provider)
        await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))

    async def test_auth_kind_claude_api_key(self) -> None:
        store = self.new_store()
        await self.run_claude_session(store, ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, REPO_DIR))
        self.assertEqual(self.stored_auth_kinds(store), ["api_key"])

    async def test_auth_kind_claude_subscription(self) -> None:
        store = self.new_store()
        await self.run_claude_session(
            store, ClaudeCodeProvider({"CLAUDE_CODE_OAUTH_TOKEN": "oat"}, REPO_DIR)
        )
        self.assertEqual(self.stored_auth_kinds(store), ["subscription"])

    async def test_auth_kind_codex_api_key(self) -> None:
        store = self.new_store()
        await self.run_codex_session(
            store, CodexProvider(model="gpt-6.2-sol", repo_dir=REPO_DIR, api_key="ck")
        )
        self.assertEqual(self.stored_auth_kinds(store), ["api_key"])

    async def test_auth_kind_codex_subscription(self) -> None:
        class FakeCodexAuth:
            async def current_text(self) -> str:
                return "{}"

            async def write_back(self, text: str) -> None:
                pass

        store = self.new_store()
        provider = CodexProvider(model="gpt-6.2-sol", repo_dir=REPO_DIR, auth=FakeCodexAuth())  # type: ignore[arg-type]
        await self.run_codex_session(store, provider)
        self.assertEqual(self.stored_auth_kinds(store), ["subscription"])

    async def test_auth_kind_failure_still_records_session(self) -> None:
        store = self.new_store()
        with mock.patch.object(
            ClaudeCodeProvider, "auth_kind", new_callable=mock.PropertyMock, side_effect=RuntimeError("x")
        ):
            result = await self.run_claude_session(
                store, ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, REPO_DIR)
            )
        self.assertEqual(result, SessionResult("Ok."))
        self.assertEqual(self.stored_auth_kinds(store), [None])

    async def test_session_record_uses_kind_model_on_codex(self) -> None:
        store = self.new_store()
        provider = CodexProvider(
            model="gpt-6.2-sol",
            repo_dir=REPO_DIR,
            api_key="ck",
            models={SessionKind.ANALYZE: "gpt-mini"},
        )
        activities, env = self.with_store(store, provider=provider)
        files = FakeSandbox.instance.files

        def on_run(cmd: str) -> None:
            if "codex exec" in cmd:
                files.written.update({ANALYSIS_PATH: "causa", FIX_PLAN_PATH: "plano"})

        FakeSandbox.instance.commands.on_run = on_run
        FakeSandbox.instance.commands.responses = {"codex exec": CODEX_SESSION_OK}
        await env.run(
            activities.analyze_failure, AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
        )
        (run,) = self.session_runs("codex exec")
        self.assertIn(" -m gpt-mini ", run["cmd"])
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        self.assertEqual(
            [row[0] for row in conn.execute("SELECT model FROM sessions")], ["gpt-mini"]
        )

    def failover_activities(
        self, *, codex_credential: bool = True
    ) -> tuple[SandboxActivities, ActivityEnvironment, TokenStore, ProviderLimitStore]:
        settings = replace(SETTINGS, credentials_key=TEST_KEY)
        registry = registry_for(settings)
        if codex_credential:
            registry.set_credential("codex", CredentialKind.API_KEY, "ck")
        registry.save_config(ProviderConfig("claude", "codex", True))
        store = self.new_store()
        limits = ProviderLimitStore(store._path)
        activities, env = self.with_store(store, registry=registry, limit_store=limits)
        self.respond_both_providers()
        return activities, env, store, limits

    def record_limit(self, limits: ProviderLimitStore, provider: str, resets_in: int | None) -> None:
        now = datetime.now(UTC)
        resets_at = int(now.timestamp()) + resets_in if resets_in is not None else None
        reason = LimitReason.FIVE_HOUR if resets_in is not None else LimitReason.API_CREDIT
        limits.record(ProviderLimit(provider, reason, resets_at, now))

    def limit_rows(self, store: TokenStore) -> list[tuple[Any, ...]]:
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        return conn.execute("SELECT * FROM provider_limits ORDER BY provider").fetchall()

    def session_rows(self, store: TokenStore) -> list[tuple[Any, ...]]:
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        return conn.execute("SELECT provider, failover_from FROM sessions").fetchall()

    async def test_session_starts_on_fallback_when_limit_recorded_by_other_run(self) -> None:
        activities, env, store, limits = self.failover_activities()
        self.record_limit(limits, "claude", 3600)
        await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        self.assertEqual(self.session_runs("claude -p"), [])
        self.assertEqual(len(self.session_runs("codex exec")), 1)
        self.assertEqual(self.session_rows(store), [("codex", "claude")])

    async def test_session_on_primary_has_no_failover_from(self) -> None:
        activities, env, store, _ = self.failover_activities()
        await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        self.assertEqual(self.session_rows(store), [("claude", None)])

    async def test_no_eligible_provider_raises_usage_limit_without_recording(self) -> None:
        activities, env, store, limits = self.failover_activities()
        self.record_limit(limits, "claude", 5 * 3600)
        self.record_limit(limits, "codex", 3600)
        before = self.limit_rows(store)
        with self.assertRaises(ApplicationError) as caught:
            await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        self.assertEqual(caught.exception.type, PROVIDER_USAGE_LIMIT)
        self.assertTrue(caught.exception.non_retryable)
        info = parse_usage_limit(caught.exception)
        claude_reset = next(row[2] for row in before if row[0] == "claude")
        self.assertEqual((info.provider, info.resets_at), ("claude", claude_reset))
        self.assertEqual(info.reason, LimitReason.FIVE_HOUR)
        self.assertEqual(self.limit_rows(store), before)
        self.assertEqual(self.session_runs("claude -p") + self.session_runs("codex exec"), [])

    async def test_create_sandbox_with_no_eligible_provider_raises_usage_limit(self) -> None:
        activities, env, _, limits = self.failover_activities()
        self.record_limit(limits, "claude", 3600)
        self.record_limit(limits, "codex", None)
        with self.assertRaises(ApplicationError) as caught:
            await env.run(activities.create_sandbox, "issue-1")
        self.assertEqual(caught.exception.type, PROVIDER_USAGE_LIMIT)
        self.assertEqual(FakeSandbox.create_calls, [])

    async def test_unusable_fallback_pauses_instead_of_not_configured(self) -> None:
        activities, env, _, limits = self.failover_activities(codex_credential=False)
        self.record_limit(limits, "claude", 3600)
        for run in (
            lambda: env.run(activities.create_sandbox, "issue-1"),
            lambda: env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)),
        ):
            with self.assertRaises(ApplicationError) as caught:
                await run()
            self.assertEqual(caught.exception.type, PROVIDER_USAGE_LIMIT)

    async def test_wrong_master_key_fallback_pauses_instead_of_not_configured(self) -> None:
        activities, env, _, limits = self.failover_activities()
        assert activities.registry is not None
        broken = ProviderStore(activities.registry.store._path, None)
        activities.registry = ProviderRegistry(SETTINGS.credentials, broken, REPO_DIR, "m")
        self.record_limit(limits, "claude", 3600)
        with self.assertRaises(ApplicationError) as caught:
            await env.run(activities.create_sandbox, "issue-1")
        self.assertEqual(caught.exception.type, PROVIDER_USAGE_LIMIT)

    async def test_stop_session_stops_every_buildable_provider(self) -> None:
        activities, env, _, _ = self.failover_activities()
        await env.run(activities.stop_session, StopSessionRequest("sbx-1"))
        cmds = [r["cmd"] for r in FakeSandbox.instance.commands.runs]
        self.assertTrue(any("pkill" in c and "laude -p" in c for c in cmds))
        self.assertTrue(any("pkill" in c and "odex exec" in c for c in cmds))

    async def test_stop_session_skips_provider_without_credential(self) -> None:
        activities, env, _, _ = self.failover_activities(codex_credential=False)
        await env.run(activities.stop_session, StopSessionRequest("sbx-1"))
        cmds = [r["cmd"] for r in FakeSandbox.instance.commands.runs]
        self.assertEqual(len([c for c in cmds if "pkill" in c]), 1)

    async def test_availability_points_to_fallback_after_primary_limit(self) -> None:
        activities, env, _, _ = self.failover_activities()
        reset = int(time.time()) + 3600
        result = await env.run(
            activities.provider_availability,
            ProviderAvailabilityRequest("claude", "five_hour", reset),
        )
        self.assertEqual(result, ProviderAvailability("codex", "claude", None, False, ("claude",)))

    async def test_availability_treats_failed_provider_as_blocked_without_store(self) -> None:
        registry = registry_for(SETTINGS)
        registry.save_config(ProviderConfig("claude"))
        activities = SandboxActivities(SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry)
        reset = int(time.time()) + 3600
        result = await self.env.run(
            activities.provider_availability,
            ProviderAvailabilityRequest("claude", "five_hour", reset),
        )
        self.assertEqual(result, ProviderAvailability(None, None, reset, False, ("claude",)))

    async def test_availability_drops_implausible_failed_reset(self) -> None:
        registry = registry_for(SETTINGS)
        activities = SandboxActivities(SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry)
        result = await self.env.run(
            activities.provider_availability,
            ProviderAvailabilityRequest("claude", "bogus", int(time.time() * 1000)),
        )
        self.assertIsNone(result.provider)
        self.assertIsNone(result.resets_at)
        self.assertTrue(result.credit_retry)

    async def test_availability_without_failed_provider_reads_store(self) -> None:
        activities, env, _, limits = self.failover_activities()
        self.record_limit(limits, "claude", 3600)
        self.record_limit(limits, "codex", 7200)
        result = await env.run(
            activities.provider_availability, ProviderAvailabilityRequest(None, "unknown", None)
        )
        self.assertIsNone(result.provider)
        self.assertEqual(result.blocked, ("claude", "codex"))

    def test_requires_provider_or_registry(self) -> None:
        with self.assertRaises(ValueError):
            SandboxActivities(SETTINGS, tokens)

    async def test_clone_repo(self) -> None:
        await self.env.run(self.activities.clone_repo, CloneRepoRequest("sbx-1", TARGET))
        run = FakeSandbox.instance.commands.runs[0]
        self.assertIn("git clone --depth 1", run["cmd"])
        self.assertIn("github.com/acme/app.git", run["cmd"])
        self.assertNotIn("gh-token", run["cmd"])
        self.assertEqual(run["envs"], {"GITHUB_TOKEN": "gh-token"})

    async def test_clone_repo_leaves_no_token_in_origin(self) -> None:
        await self.env.run(self.activities.clone_repo, CloneRepoRequest("sbx-1", TARGET))
        runs = FakeSandbox.instance.commands.runs
        self.assertEqual(runs[0]["envs"], {"GITHUB_TOKEN": "gh-token"})
        self.assertIn(
            "git remote set-url origin https://github.com/acme/app.git",
            [r["cmd"] for r in runs],
        )
        self.assertFalse(any("gh-token" in r["cmd"] for r in runs))

    async def test_clone_repo_skips_existing(self) -> None:
        FakeSandbox.instance.files.existing.add(f"{REPO_DIR}/.git")
        await self.env.run(self.activities.clone_repo, CloneRepoRequest("sbx-1", TARGET))
        cmds = [r["cmd"] for r in FakeSandbox.instance.commands.runs]
        self.assertEqual(cmds, ["git remote set-url origin https://github.com/acme/app.git"])

    def claude_saves_plan(self, content: str = "# Plano\n1. fazer") -> None:
        files = FakeSandbox.instance.files

        def on_run(cmd: str) -> None:
            if "claude -p" in cmd:
                files.written[PLAN_FILE] = content

        FakeSandbox.instance.commands.on_run = on_run
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "system", "subtype": "init"},
            {"type": "assistant", "message": {}},
            {"type": "result", "subtype": "success", "result": "Plano salvo."},
        )

    async def test_generate_plan(self) -> None:
        self.claude_saves_plan()
        plan = await self.env.run(
            self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
        )
        self.assertEqual(plan, "# Plano\n1. fazer")
        files = FakeSandbox.instance.files
        self.assertIn("ENG-12", files.written["/home/user/prompt.md"])
        self.assertTrue(files.written[SKILL_DEST].startswith("---\nname: writing-plans"))
        (run,) = FakeSandbox.instance.commands.runs
        self.assertIn("claude -p", run["cmd"])
        self.assertIn("--output-format stream-json", run["cmd"])
        self.assertIn("Skill", run["cmd"])
        # Absoluta (//): regra relativa segue o cwd do Bash e nega o Write depois de um `cd`.
        self.assertIn("Edit(//home/user/repo/docs/superpowers/plans/ENG-12.md)", run["cmd"])
        self.assertNotIn("Bash", run["cmd"])
        self.assertEqual(run["cwd"], REPO_DIR)
        self.assertNotIn("anthropic-key", run["cmd"])
        self.assertTrue(self.heartbeats)
        self.assertNotIn("Divisão proposta", files.written["/home/user/prompt.md"])

    async def test_generate_plan_passes_limits_to_prompt(self) -> None:
        self.claude_saves_plan()
        await self.env.run(
            self.activities.generate_plan,
            PlanRequest(sandbox_id="sbx-1", issue=ISSUE, split_limits=SplitLimits(8, 20)),
        )
        prompt = FakeSandbox.instance.files.written["/home/user/prompt.md"]
        self.assertIn("## Divisão proposta", prompt)

    async def test_generate_plan_removes_stale_plan(self) -> None:
        FakeSandbox.instance.files.written[PLAN_FILE] = "antigo"
        self.claude_saves_plan("novo")
        plan = await self.env.run(
            self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
        )
        self.assertEqual(plan, "novo")
        self.assertIn(PLAN_FILE, FakeSandbox.instance.files.removed)

    async def test_generate_plan_missing_file(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "success", "result": "Plano salvo."}
        )
        with self.assertRaises(ApplicationError):
            await self.env.run(
                self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
            )

    async def test_generate_plan_error_result(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "error_max_turns", "is_error": True}
        )
        with self.assertRaises(ApplicationError):
            await self.env.run(
                self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
            )

    async def test_generate_plan_without_result(self) -> None:
        FakeSandbox.instance.commands.stdout = "não é json\n"
        with self.assertRaises(ApplicationError):
            await self.env.run(
                self.activities.generate_plan, PlanRequest(sandbox_id="sbx-1", issue=ISSUE)
            )

    async def run_commit_plan(self, remote: str) -> str:
        FakeSandbox.instance.files.existing.add(PLAN_FILE)
        FakeSandbox.instance.commands.responses = {"rev-parse": "abc123\n", "ls-remote": remote}
        return await self.env.run(
            self.activities.commit_plan, CommitPlanRequest("sbx-1", "ENG-12", TARGET)
        )

    def commands(self) -> list[str]:
        return [run["cmd"] for run in FakeSandbox.instance.commands.runs]

    async def test_commit_plan_pushes_new_branch(self) -> None:
        branch = await self.run_commit_plan(remote="")
        self.assertEqual(branch, "factory/ENG-12")
        self.assertEqual(
            self.commands(),
            [
                "git checkout -B factory/ENG-12",
                "git add docs/superpowers/plans/ENG-12.md",
                "git diff --cached --quiet || git -c core.hooksPath=/dev/null"
                ' -c user.name="software-factory"'
                ' -c user.email="software-factory@users.noreply.github.com"'
                ' commit -m "docs: plano de implementação ENG-12"',
                "git rev-parse HEAD",
                f"git ls-remote --heads {AUTHED_URL} refs/heads/factory/ENG-12",
                f"git -c core.hooksPath=/dev/null push {AUTHED_URL} HEAD:refs/heads/factory/ENG-12",
            ],
        )
        for run in FakeSandbox.instance.commands.runs:
            self.assertEqual(run["cwd"], REPO_DIR)
            self.assertNotIn("gh-token", run["cmd"])

    async def test_commit_plan_pushes_with_fresh_token(self) -> None:
        calls = 0

        async def tokens(repo: str) -> str:
            nonlocal calls
            calls += 1
            return f"tok-{calls}"

        activities = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry_for(SETTINGS)
        )
        await self.env.run(activities.clone_repo, CloneRepoRequest("sbx-1", TARGET))
        FakeSandbox.instance.files.existing.add(PLAN_FILE)
        FakeSandbox.instance.commands.responses = {"rev-parse": "abc123\n", "ls-remote": ""}
        await self.env.run(
            activities.commit_plan, CommitPlanRequest("sbx-1", "ENG-12", TARGET)
        )
        runs = FakeSandbox.instance.commands.runs
        push = next(r for r in runs if " push " in r["cmd"])
        self.assertIn("x-access-token:$GITHUB_TOKEN@github.com/acme/app.git", push["cmd"])
        self.assertEqual(push["envs"], {"GITHUB_TOKEN": "tok-2"})
        ls_remote = next(r for r in runs if "ls-remote" in r["cmd"])
        self.assertIn("x-access-token:$GITHUB_TOKEN@github.com/acme/app.git", ls_remote["cmd"])
        self.assertEqual(ls_remote["envs"], {"GITHUB_TOKEN": "tok-2"})
        self.assertEqual(calls, 2)  # clone_repo + commit_plan (uma vez)

    async def test_commit_plan_idempotent_after_push(self) -> None:
        branch = await self.run_commit_plan(remote="abc123\trefs/heads/factory/ENG-12\n")
        self.assertEqual(branch, "factory/ENG-12")
        self.assertFalse(any(" push " in cmd for cmd in self.commands()))

    async def test_commit_plan_rejects_diverged_remote(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_commit_plan(remote="zzz999\trefs/heads/factory/ENG-12\n")
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("factory/ENG-12", str(ctx.exception))
        self.assertFalse(any(" push " in cmd for cmd in self.commands()))

    async def test_commit_plan_missing_plan_file(self) -> None:
        with self.assertRaises(ApplicationError):
            await self.env.run(
                self.activities.commit_plan,
                CommitPlanRequest(sandbox_id="sbx-1", identifier="ENG-12", target=TARGET),
            )
        self.assertEqual(self.commands(), [])

    async def test_clone_branch(self) -> None:
        FakeSandbox.instance.commands.responses = {"rev-parse": "abc123\n"}
        sha = await self.env.run(
            self.activities.clone_branch, CloneBranchRequest("sbx-1", "ENG-12", TARGET)
        )
        self.assertEqual(sha, "abc123")
        runs = FakeSandbox.instance.commands.runs
        self.assertIn("git clone --depth 50 --branch factory/ENG-12", runs[0]["cmd"])
        self.assertIn("$GITHUB_TOKEN@github.com/acme/app.git", runs[0]["cmd"])
        self.assertEqual(runs[0]["envs"], {"GITHUB_TOKEN": "gh-token"})
        self.assertEqual(
            self.commands()[1:],
            [
                "git remote set-url origin https://github.com/acme/app.git",
                'git config user.name "software-factory"',
                'git config user.email "software-factory@users.noreply.github.com"',
                "git rev-parse refs/remotes/origin/factory/ENG-12",
            ],
        )
        for run in runs:
            self.assertNotIn("gh-token", run["cmd"])
        for run in runs[1:]:
            self.assertEqual(run["cwd"], REPO_DIR)

    async def test_clone_branch_full_history(self) -> None:
        FakeSandbox.instance.commands.responses = {"rev-parse": "abc123\n"}
        await self.env.run(
            self.activities.clone_branch,
            CloneBranchRequest("sbx-1", "ENG-12", TARGET, full_history=True),
        )
        clone = FakeSandbox.instance.commands.runs[0]["cmd"]
        self.assertIn("git clone --branch factory/ENG-12", clone)
        self.assertNotIn("--depth", clone)

    async def test_clone_branch_uses_target_repo(self) -> None:
        FakeSandbox.instance.commands.responses = {"rev-parse": "abc123\n"}
        await self.env.run(
            self.activities.clone_branch,
            CloneBranchRequest("sbx-1", "ENG-12", RepoTarget("acme/api", "npm test")),
        )
        runs = FakeSandbox.instance.commands.runs
        self.assertIn("x-access-token:$GITHUB_TOKEN@github.com/acme/api.git", runs[0]["cmd"])
        self.assertIn("git remote set-url origin https://github.com/acme/api.git", self.commands())
        self.assertFalse(any("acme/app" in cmd for cmd in self.commands()))

    async def test_clone_branch_retry_skips_clone_but_resets_origin(self) -> None:
        FakeSandbox.instance.files.existing.add(f"{REPO_DIR}/.git")
        FakeSandbox.instance.commands.responses = {"rev-parse": "abc123\n"}
        await self.env.run(
            self.activities.clone_branch, CloneBranchRequest("sbx-1", "ENG-12", TARGET)
        )
        commands = self.commands()
        self.assertFalse(any("git clone" in cmd for cmd in commands))
        self.assertIn("git remote set-url origin https://github.com/acme/app.git", commands)
        self.assertEqual(commands[-1], "git rev-parse refs/remotes/origin/factory/ENG-12")

    async def test_implement_plan(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "assistant", "message": {}},
            {"type": "result", "subtype": "success", "result": "Implementado."},
        )
        result = await self.env.run(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.assertEqual(result, SessionResult("Implementado."))
        self.assertIn("ENG-12", FakeSandbox.instance.files.written["/home/user/implement-prompt.md"])
        (run,) = FakeSandbox.instance.commands.runs
        self.assertIn("cat /home/user/implement-prompt.md | claude -p", run["cmd"])
        self.assertIn("--output-format stream-json", run["cmd"])
        self.assertIn("--permission-mode bypassPermissions", run["cmd"])
        self.assertEqual(run["cwd"], REPO_DIR)
        self.assertTrue(self.heartbeats)

    async def test_implement_plan_prompt_uses_provider_skills_dir(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(RESULT_EVENT_OK)
        await self.env.run(self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        prompt = FakeSandbox.instance.files.written[IMPLEMENT_PROMPT_PATH]
        self.assertIn(f"{SKILLS_DEST_DIR}/requesting-code-review/code-reviewer.md", prompt)

    async def test_implement_fix_prompt_uses_provider_skills_dir(self) -> None:
        self.claude_writes({})
        await self.env.run(
            self.activities.implement_fix, FixRequest("sbx-1", ISSUE, "causa", "plano", TARGET)
        )
        prompt = FakeSandbox.instance.files.written[FIX_PROMPT_PATH]
        self.assertIn(f"{SKILLS_DEST_DIR}/requesting-code-review/code-reviewer.md", prompt)

    async def test_implement_plan_prompt_uses_codex_skills_dir(self) -> None:
        provider = CodexProvider(model="gpt-6.2-sol", repo_dir=REPO_DIR, api_key="ck")
        activities, env = self.with_store(self.new_store(), provider=provider)
        FakeSandbox.instance.commands.responses = {"codex exec": CODEX_SESSION_OK}
        await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        prompt = FakeSandbox.instance.files.written[IMPLEMENT_PROMPT_PATH]
        self.assertIn(f"{CODEX_SKILLS_DIR}/requesting-code-review/code-reviewer.md", prompt)

    async def test_implement_plan_error_result(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "error_max_turns", "is_error": True}
        )
        with self.assertRaises(ApplicationError):
            await self.env.run(
                self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
            )

    def with_notifier(self, notifier: FakeNotifier) -> SandboxActivities:
        return SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, usage_notifier=notifier,
            registry=registry_for(SETTINGS),
        )

    async def test_implement_plan_notifies_usage(self) -> None:
        notifier = FakeNotifier()
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Implementado."}
        )
        result = await self.env.run(
            self.with_notifier(notifier).implement_plan,
            ImplementRequest("sbx-1", ISSUE, TARGET),
        )
        self.assertEqual(result, SessionResult("Implementado."))
        source = f"{self.env.info.workflow_id}/{self.env.info.activity_type}"
        self.assertEqual(notifier.alerts, [UsageAlert("five_hour", 0.85, USAGE_RESET, source)])

    async def test_usage_notifier_failure_does_not_fail_session(self) -> None:
        notifier = FakeNotifier(RuntimeError("temporal fora"))
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Implementado."}
        )
        result = await self.env.run(
            self.with_notifier(notifier).implement_plan,
            ImplementRequest("sbx-1", ISSUE, TARGET),
        )
        self.assertEqual(result, SessionResult("Implementado."))
        self.assertEqual(len(notifier.alerts), 1)

    async def test_usage_watcher_error_does_not_fail_session(self) -> None:
        notifier = FakeNotifier()
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Ok."}
        )
        with mock.patch(
            "software_factory.providers.claude_stream.UsageWatcher.feed",
            side_effect=RecursionError("json aninhado"),
        ):
            result = await self.env.run(
                self.with_notifier(notifier).implement_plan,
                ImplementRequest("sbx-1", ISSUE, TARGET),
            )
        self.assertEqual(result, SessionResult("Ok."))

    def with_store(
        self, store: TokenStore, workflow_id: str = "implement-issue-abc", **kwargs: Any
    ) -> tuple[SandboxActivities, ActivityEnvironment]:
        env = ActivityEnvironment()
        env.info = replace(env.info, workflow_id=workflow_id)
        kwargs.setdefault("registry", registry_for(SETTINGS))
        activities = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, token_store=store, **kwargs
        )
        return activities, env

    def new_store(self) -> TokenStore:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return TokenStore(os.path.join(tmp.name, "tokens.db"))

    async def test_records_session_usage(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        activities, env = self.with_store(store)
        await env.run(
            activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        usage = store.issue_usage("abc")
        self.assertEqual(usage.stages["implement"].tokens, TokenCounts(4, 175, 40261, 37118))
        self.assertFalse(usage.stages["implement"].partial)

    async def test_record_session_saves_provider_name(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        activities, env = self.with_store(store)
        await env.run(
            activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT provider FROM sessions").fetchone()[0], "claude")

    def kind_and_round(self, store: TokenStore) -> list[tuple[str | None, int | None]]:
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        return conn.execute("SELECT session_kind, round FROM sessions ORDER BY rowid").fetchall()

    async def test_records_session_kind_without_round(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        activities, env = self.with_store(store)
        await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        self.assertEqual(self.kind_and_round(store), [("implement", None)])

    async def test_fix_records_attempt_as_round(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        activities, env = self.with_store(store)
        await env.run(
            activities.implement_fix, FixRequest("sbx-1", ISSUE, "a", "p", TARGET, attempt=3)
        )
        await env.run(activities.implement_fix, FixRequest("sbx-1", ISSUE, "a", "p", TARGET))
        self.assertEqual(self.kind_and_round(store), [("fix", 3), ("fix", None)])

    async def test_analyze_round_uses_last_attempt_number(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        files = FakeSandbox.instance.files

        def on_run(cmd: str) -> None:
            if "claude -p" in cmd:
                files.written.update({ANALYSIS_PATH: "causa", FIX_PLAN_PATH: "plano"})

        FakeSandbox.instance.commands.on_run = on_run
        activities, env = self.with_store(store)
        # O workflow manda só as últimas tentativas: a rodada é o número absoluto, não o tamanho.
        attempts = (FixAttempt(4, "a", "FAILED"), FixAttempt(5, "b", "FAILED"))
        await env.run(
            activities.analyze_failure,
            AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET, attempts=attempts),
        )
        await env.run(
            activities.analyze_failure, AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
        )
        self.assertEqual(self.kind_and_round(store), [("analyze", 6), ("analyze", 1)])

    async def test_records_usage_when_session_times_out(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(INIT_EVENT, ASSISTANT_EVENT)

        def time_out(cmd: str) -> None:
            raise TimeoutException("context deadline exceeded")

        FakeSandbox.instance.commands.on_run = time_out
        activities, env = self.with_store(store)
        with self.assertRaises(TimeoutException):
            await env.run(
                activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
            )
        self.assertTrue(store.issue_usage("abc").stages["implement"].partial)

    async def test_store_error_does_not_fail_session(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        activities, env = self.with_store(store)
        with mock.patch.object(store, "record", side_effect=sqlite3.OperationalError("locked")):
            result = await env.run(
                activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
            )
        self.assertEqual(result, SessionResult("Ok."))

    async def test_no_record_outside_issue_workflow(self) -> None:
        store = self.new_store()
        FakeSandbox.instance.commands.stdout = stream(
            INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK
        )
        activities, env = self.with_store(store, workflow_id="outro-x")
        with mock.patch.object(store, "record") as record:
            result = await env.run(
                activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
            )
        self.assertEqual(result, SessionResult("Ok."))
        record.assert_not_called()

    async def test_usage_alert_still_fires(self) -> None:
        store = self.new_store()
        notifier = FakeNotifier()
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Ok."}
        )
        activities, env = self.with_store(store, usage_notifier=notifier)
        await env.run(
            activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.assertEqual(len(notifier.alerts), 1)
        self.assertEqual(store.issue_usage("abc").stages["implement"].tokens, TokenCounts())

    async def test_run_tests_not_watched(self) -> None:
        notifier = FakeNotifier()
        FakeSandbox.instance.commands.stdout = stream(USAGE_EVENT)
        result = await self.env.run(
            self.with_notifier(notifier).run_tests, RunTestsRequest("sbx-1", TARGET)
        )
        self.assertTrue(result.passed)
        self.assertEqual(notifier.alerts, [])

    async def test_no_notifier(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            USAGE_EVENT, {"type": "result", "subtype": "success", "result": "Implementado."}
        )
        result = await self.env.run(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.assertEqual(result, SessionResult("Implementado."))

    async def test_run_tests_green(self) -> None:
        FakeSandbox.instance.commands.stdout = "5 passed"
        result = await self.env.run(self.activities.run_tests, RunTestsRequest("sbx-1", TARGET))
        self.assertEqual(result, TestRunResult(True, "5 passed"))
        self.assertEqual(result.signature, "")
        self.assertEqual(result.failed_tests, ())
        (run,) = FakeSandbox.instance.commands.runs
        self.assertEqual(run["cmd"], "python -m pytest")
        self.assertEqual(run["cwd"], REPO_DIR)

    async def test_run_tests_uses_target_command(self) -> None:
        await self.env.run(
            self.activities.run_tests, RunTestsRequest("sbx-1", RepoTarget("acme/app", "npm test"))
        )
        runs = FakeSandbox.instance.commands.runs
        self.assertEqual(runs[-1]["cmd"], "npm test")

    async def test_implement_prompt_uses_target_command(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "success", "result": "Implementado."}
        )
        await self.env.run(
            self.activities.implement_plan,
            ImplementRequest("sbx-1", ISSUE, RepoTarget("acme/app", "npm test")),
        )
        prompt = FakeSandbox.instance.files.written["/home/user/implement-prompt.md"]
        self.assertIn("`npm test`", prompt)
        self.assertNotIn("python -m pytest", prompt)

    async def test_run_tests_red(self) -> None:
        FakeSandbox.instance.commands.fail = {"pytest": ("x" * 5000, "FAILED test_a", 1)}
        result = await self.env.run(self.activities.run_tests, RunTestsRequest("sbx-1", TARGET))
        self.assertFalse(result.passed)
        self.assertEqual(len(result.output), 4000)
        self.assertTrue(result.output.endswith("FAILED test_a"))
        self.assertEqual(result.failed_tests, ("test_a",))
        self.assertEqual(result.signature, failure_signature("x" * 5000 + "\nFAILED test_a"))

    async def test_run_tests_timeout_is_red(self) -> None:
        def time_out(cmd: str) -> None:
            raise TimeoutException("context deadline exceeded")

        FakeSandbox.instance.commands.on_run = time_out
        result = await self.env.run(self.activities.run_tests, RunTestsRequest("sbx-1", TARGET))
        self.assertFalse(result.passed)
        self.assertIn("o comando de testes estourou o timeout de 10 min", result.output)

    async def test_timeout_message_has_stable_signature(self) -> None:
        signatures = []
        for text in ("context deadline exceeded", "deadline exceeded after 600.2s"):

            def time_out(cmd: str, text: str = text) -> None:
                raise TimeoutException(text)

            FakeSandbox.instance.commands.on_run = time_out
            result = await self.env.run(
                self.activities.run_tests, RunTestsRequest("sbx-1", TARGET)
            )
            self.assertNotEqual(result.signature, "")
            signatures.append(result.signature)
        self.assertEqual(signatures[0], signatures[1])
        self.assertEqual(signatures[0], failure_signature(TIMEOUT_SIGNATURE_TEXT))

    async def run_commit_implementation(self, head: str, remote: str, **kwargs: Any) -> str:
        FakeSandbox.instance.commands.responses = {"rev-parse": head, "ls-remote": remote}
        return await self.env.run(
            self.activities.commit_implementation,
            CommitImplementationRequest(
                sandbox_id="sbx-1", identifier="ENG-12", base_sha="abc123", target=TARGET,
                **kwargs,
            ),
        )

    async def test_commit_implementation_checkpoint_message(self) -> None:
        await self.run_commit_implementation(
            "def456\n",
            "abc123\trefs/heads/factory/ENG-12\n",
            message="wip: tentativa 1 de ENG-12 (testes vermelhos)",
            require_changes=False,
        )
        runs = FakeSandbox.instance.commands.runs
        commit = next(r["cmd"] for r in runs if " commit " in r["cmd"])
        self.assertIn('-m "wip: tentativa 1 de ENG-12 (testes vermelhos)"', commit)
        self.assertTrue(any(" push " in r["cmd"] for r in runs))

    async def test_commit_implementation_no_changes_allowed(self) -> None:
        result = await self.run_commit_implementation(
            "abc123\n", "abc123\trefs/heads/factory/ENG-12\n", require_changes=False
        )
        self.assertEqual(result, "abc123")
        runs = FakeSandbox.instance.commands.runs
        self.assertFalse(any(" push " in r["cmd"] for r in runs))
        self.assertFalse(any("ls-remote" in r["cmd"] for r in runs))

    async def test_commit_implementation_pushes(self) -> None:
        branch = await self.run_commit_implementation(
            "def456\n", "abc123\trefs/heads/factory/ENG-12\n"
        )
        self.assertEqual(branch, "def456")
        runs = FakeSandbox.instance.commands.runs
        self.assertEqual(runs[0]["cmd"], "git add -A")
        self.assertIn(
            'git -c core.hooksPath=/dev/null commit -m "feat: implementa ENG-12"', runs[1]["cmd"]
        )
        self.assertEqual(
            runs[-1]["cmd"],
            'git -c core.hooksPath=/dev/null push "https://x-access-token:$GITHUB_TOKEN@github.com/acme/app.git"'
            " HEAD:refs/heads/factory/ENG-12",
        )
        self.assertEqual(runs[-1]["envs"], {"GITHUB_TOKEN": "gh-token"})
        ls_remote = next(run for run in runs if "ls-remote" in run["cmd"])
        self.assertEqual(ls_remote["envs"], {"GITHUB_TOKEN": "gh-token"})
        for run in runs:
            self.assertNotIn("gh-token", run["cmd"])
            self.assertEqual(run["cwd"], REPO_DIR)

    async def test_commit_implementation_commits_merge_in_progress(self) -> None:
        await self.run_commit_implementation(
            "def456\n",
            "abc123\trefs/heads/factory/ENG-12\n",
            message="merge: main em factory/ENG-12",
            require_changes=False,
        )
        commit = next(r["cmd"] for r in FakeSandbox.instance.commands.runs if " commit " in r["cmd"])
        # Com MERGE_HEAD, commita mesmo sem diferença contra o HEAD (commit de merge).
        self.assertIn("git rev-parse -q --verify MERGE_HEAD", commit)
        self.assertIn('-m "merge: main em factory/ENG-12"', commit)

    async def test_commit_implementation_idempotent_after_push(self) -> None:
        branch = await self.run_commit_implementation(
            "def456\n", "def456\trefs/heads/factory/ENG-12\n"
        )
        self.assertEqual(branch, "def456")
        self.assertFalse(any(" push " in cmd for cmd in self.commands()))

    async def test_commit_implementation_rejects_no_changes(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_commit_implementation("abc123\n", "abc123\trefs/heads/factory/ENG-12\n")
        self.assertTrue(ctx.exception.non_retryable)
        self.assertFalse(any("ls-remote" in cmd or " push " in cmd for cmd in self.commands()))

    async def test_commit_implementation_rejects_moved_remote(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_commit_implementation("def456\n", "zzz999\trefs/heads/factory/ENG-12\n")
        self.assertTrue(ctx.exception.non_retryable)
        self.assertFalse(any(" push " in cmd for cmd in self.commands()))

    async def run_resolve_conflicts(
        self, after_claude: dict[str, str], conflicted: str = "a.py\nsrc/b c.py\n"
    ) -> ConflictResolution:
        commands = FakeSandbox.instance.commands
        commands.fail = {"merge --no-commit": ("", "CONFLICT", 1)}
        commands.responses = {"--diff-filter=U": conflicted, "MERGE_HEAD": "yes"}

        def on_run(cmd: str) -> None:
            if "claude -p" in cmd:
                commands.responses = {"--diff-filter=U": "", "MERGE_HEAD": "yes", **after_claude}

        commands.on_run = on_run
        commands.stdout = ""
        original_run = commands.run

        async def run(cmd: str, **kwargs: Any) -> FakeResult:
            if "claude -p" in cmd:
                commands.stdout = stream(RESULT_EVENT_OK)
                try:
                    return await original_run(cmd, **kwargs)
                finally:
                    commands.stdout = ""
            return await original_run(cmd, **kwargs)

        commands.run = run  # type: ignore[method-assign]
        return await self.env.run(
            self.activities.resolve_conflicts,
            ResolveConflictsRequest("sbx-1", ISSUE, TARGET, "main"),
        )

    async def test_resolve_conflicts_merges_and_runs_claude(self) -> None:
        result = await self.run_resolve_conflicts({})
        self.assertEqual(
            result, ConflictResolution(("a.py", "src/b c.py"), (), SessionResult("Ok."))
        )
        runs = FakeSandbox.instance.commands.runs
        fetch = runs[0]
        self.assertIn(
            '"https://x-access-token:$GITHUB_TOKEN@github.com/acme/app.git"'
            " +refs/heads/main:refs/remotes/origin/main",
            fetch["cmd"],
        )
        self.assertEqual(fetch["envs"], {"GITHUB_TOKEN": "gh-token"})
        self.assertIn(
            "git -c core.hooksPath=/dev/null merge --no-commit --no-ff origin/main",
            runs[1]["cmd"],
        )
        claude = next(r for r in runs if "claude -p" in r["cmd"])
        self.assertIn("bypassPermissions", claude["cmd"])
        prompt = FakeSandbox.instance.files.written[CONFLICT_PROMPT_PATH]
        self.assertIn("- `src/b c.py`", prompt)
        self.assertIn("origin/main", prompt)
        grep = next(r["cmd"] for r in runs if " grep " in r["cmd"])
        self.assertIn("-- a.py 'src/b c.py'", grep)
        for run in runs:
            self.assertNotIn("gh-token", run["cmd"])
        self.assertFalse(any(" commit" in r["cmd"] or " push " in r["cmd"] for r in runs))

    async def test_resolve_conflicts_reports_markers_left(self) -> None:
        result = await self.run_resolve_conflicts({"grep -l": "a.py\n"})
        self.assertEqual(result.unresolved, ("a.py",))

    async def test_resolve_conflicts_reports_aborted_merge(self) -> None:
        result = await self.run_resolve_conflicts({"MERGE_HEAD": "no"})
        self.assertEqual(result.unresolved, ("(merge de origin/main desfeito)",))

    async def test_resolve_conflicts_clean_merge_skips_claude(self) -> None:
        commands = FakeSandbox.instance.commands
        commands.responses = {"--diff-filter=U": ""}
        result = await self.env.run(
            self.activities.resolve_conflicts,
            ResolveConflictsRequest("sbx-1", ISSUE, TARGET, "main"),
        )
        self.assertEqual(result, ConflictResolution())
        self.assertFalse(any("claude -p" in cmd for cmd in self.commands()))

    def claude_writes(self, files_to_write: dict[str, str]) -> None:
        files = FakeSandbox.instance.files

        def on_run(cmd: str) -> None:
            if "claude -p" in cmd:
                files.written.update(files_to_write)

        FakeSandbox.instance.commands.on_run = on_run
        FakeSandbox.instance.commands.stdout = stream(
            {"type": "result", "subtype": "success", "result": "<texto do result>"}
        )

    async def test_analyze_failure_returns_plan(self) -> None:
        self.claude_writes({ANALYSIS_PATH: "causa", FIX_PLAN_PATH: "plano"})
        result = await self.env.run(
            self.activities.analyze_failure, AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
        )
        self.assertEqual(result, FixAnalysis(analysis="causa", plan="plano"))
        files = FakeSandbox.instance.files.written
        self.assertIn(f"{SKILLS_DEST_DIR}/systematic-debugging/SKILL.md", files)
        self.assertIn(f"{SKILLS_DEST_DIR}/writing-plans/SKILL.md", files)
        runs = FakeSandbox.instance.commands.runs
        self.assertTrue(any(f"rm -rf {FIX_DIR}" in r["cmd"] for r in runs))
        self.assertTrue(self.heartbeats)

    async def test_analyze_failure_returns_question(self) -> None:
        self.claude_writes({ANALYSIS_PATH: "causa", QUESTION_PATH: "Trocar o ORM?"})
        result = await self.env.run(
            self.activities.analyze_failure, AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
        )
        self.assertEqual(result, FixAnalysis(analysis="causa", question="Trocar o ORM?"))

    async def test_analyze_failure_without_plan_or_question(self) -> None:
        self.claude_writes({ANALYSIS_PATH: "causa"})
        with self.assertRaises(ApplicationError):
            await self.env.run(
                self.activities.analyze_failure, AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
            )

    async def test_implement_fix_writes_plan_and_runs_claude(self) -> None:
        self.claude_writes({})
        result = await self.env.run(
            self.activities.implement_fix, FixRequest("sbx-1", ISSUE, "causa", "plano", TARGET)
        )
        files = FakeSandbox.instance.files.written
        self.assertEqual(files[FIX_PLAN_PATH], "plano")
        self.assertEqual(files[ANALYSIS_PATH], "causa")
        self.assertIn(FIX_PROMPT_PATH, files)
        self.assertEqual(result, SessionResult("<texto do result>"))

    async def test_implement_fix_reports_denial(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(DENIED_RESULT_EVENT)
        result = await self.env.run(
            self.activities.implement_fix, FixRequest("sbx-1", ISSUE, "causa", "plano", TARGET)
        )
        self.assertEqual(result.denied, (Denial("Edit", ".claude/commands/research-week.md"),))

    async def test_implement_plan_reports_denial(self) -> None:
        FakeSandbox.instance.commands.stdout = stream(DENIED_RESULT_EVENT)
        result = await self.env.run(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.assertTrue(result.permission_denied)

    async def test_kill_sandbox(self) -> None:
        await self.env.run(self.activities.kill_sandbox, "sbx-1")
        self.assertEqual(FakeSandbox.killed, ["sbx-1"])


def index_of(marker: str, cmds: list[str]) -> int:
    return next(i for i, cmd in enumerate(cmds) if marker in cmd)


class TestShutdownCheckpoint(unittest.IsolatedAsyncioTestCase):
    """Parada planejada (SIGTERM): a sessão cancelada por shutdown faz o checkpoint."""

    def setUp(self) -> None:
        FakeSandbox.reset()
        self.activities = SandboxActivities(
            SETTINGS, tokens, sandbox_cls=FakeSandbox, registry=registry_for(SETTINGS)
        )
        self.env = ActivityEnvironment()
        self.env.on_heartbeat = lambda *details: None
        commands = FakeSandbox.instance.commands
        commands.responses = {
            "rev-parse refs/remotes/origin": "sha-base",
            "rev-parse HEAD": "sha-new",
            "ls-remote": "sha-base\trefs/heads/factory/ENG-12",
        }
        self.blocker = "claude -p"
        never = asyncio.Event()

        async def hook(cmd: str) -> None:
            if self.blocker in cmd:
                await never.wait()

        commands.hook = hook

    def cmds(self) -> list[str]:
        return [r["cmd"] for r in FakeSandbox.instance.commands.runs]

    async def start(self, fn: Any, request: Any) -> "asyncio.Task[Any]":
        task = asyncio.create_task(self.env.run(fn, request))
        for _ in range(200):
            if any(self.blocker in c for c in self.cmds()):
                return task
            await asyncio.sleep(0.01)
        self.fail("a sessão não começou")

    async def shutdown_during(self, fn: Any, request: Any) -> ApplicationError:
        task = await self.start(fn, request)
        self.env.worker_shutdown()
        self.env.cancel(ActivityCancellationDetails(worker_shutdown=True))
        with self.assertRaises(ApplicationError) as ctx:
            await task
        return ctx.exception

    async def test_shutdown_during_implement_checkpoints_and_interrupts(self) -> None:
        error = await self.shutdown_during(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.assertEqual(error.type, "SessionInterrupted")
        cmds = self.cmds()
        self.assertTrue(any("pkill" in c for c in cmds))
        self.assertTrue(
            any('commit -m "wip: implementação de ENG-12 (sessão interrompida)"' in c for c in cmds)
        )
        self.assertTrue(any(" push " in c for c in cmds))
        self.assertLess(index_of("pkill", cmds), index_of("git add -A", cmds))

    async def test_shutdown_during_fix_uses_correcao_stage(self) -> None:
        error = await self.shutdown_during(
            self.activities.implement_fix, FixRequest("sbx-1", ISSUE, "a", "p", TARGET)
        )
        self.assertEqual(error.type, "SessionInterrupted")
        self.assertTrue(
            any('commit -m "wip: correção de ENG-12 (sessão interrompida)"' in c for c in self.cmds())
        )

    async def test_shutdown_during_analysis_stops_without_commit(self) -> None:
        error = await self.shutdown_during(
            self.activities.analyze_failure, AnalyzeRequest("sbx-1", ISSUE, "FAILED", TARGET)
        )
        self.assertEqual(error.type, "SessionInterrupted")
        cmds = self.cmds()
        self.assertTrue(any("pkill" in c for c in cmds))
        self.assertFalse(any("git add" in c or " push " in c for c in cmds))

    async def test_shutdown_checkpoint_push_failure_still_interrupts(self) -> None:
        FakeSandbox.instance.commands.fail = {" push ": ("", "rejected", 1)}
        error = await self.shutdown_during(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.assertEqual(error.type, "SessionInterrupted")

    async def test_cancel_without_shutdown_propagates_without_checkpoint(self) -> None:
        task = await self.start(
            self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET)
        )
        self.env.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        cmds = self.cmds()
        self.assertFalse(any("pkill" in c or " commit " in c for c in cmds))

    async def test_shutdown_during_tests_interrupts_without_checkpoint(self) -> None:
        self.blocker = TARGET.test_command
        error = await self.shutdown_during(
            self.activities.run_tests, RunTestsRequest("sbx-1", TARGET)
        )
        self.assertEqual(error.type, "SessionInterrupted")
        self.assertFalse(any(c.startswith("git") for c in self.cmds()))

    async def test_shutdown_before_the_ai_command_still_interrupts(self) -> None:
        # Cancel fora do comando da IA (prepare, connect, escrita do prompt): sem checkpoint,
        # mas ainda SessionInterrupted, não "cancelado" (que viraria WorkerShutdown no Core).
        files = FakeSandbox.instance.files
        started, never = asyncio.Event(), asyncio.Event()
        original = files.write

        async def write(path: str, data: str, **kwargs: Any) -> None:
            if path == IMPLEMENT_PROMPT_PATH:
                started.set()
                await never.wait()
            await original(path, data, **kwargs)

        files.write = write  # type: ignore[method-assign]
        task = asyncio.create_task(
            self.env.run(self.activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
        )
        await asyncio.wait_for(started.wait(), timeout=5)
        self.env.worker_shutdown()
        self.env.cancel(ActivityCancellationDetails(worker_shutdown=True))
        with self.assertRaises(ApplicationError) as ctx:
            await task
        self.assertEqual(ctx.exception.type, "SessionInterrupted")
        self.assertFalse(any(" commit " in c for c in self.cmds()))

    async def test_stop_session_stops_the_provider_process(self) -> None:
        await self.env.run(self.activities.stop_session, StopSessionRequest("sbx-1"))
        self.assertTrue(any("pkill" in c for c in self.cmds()))


class TestRunTestsLog(unittest.IsolatedAsyncioTestCase):
    __test__ = True

    def setUp(self) -> None:
        FakeSandbox.reset()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.log_dir = self.tmp / "session-logs"
        self.db = str(self.tmp / "factory.db")
        self.log_store = LogStore(self.db)
        self.activities = self.make()
        env = ActivityEnvironment()
        env.info = replace(env.info, workflow_id="implement-issue-abc")
        self.env = env

    def make(self, log_dir: str | None = "default", log_store: Any = "default") -> SandboxActivities:
        return SandboxActivities(
            replace(SETTINGS, log_dir=str(self.log_dir) if log_dir == "default" else log_dir),
            tokens,
            sandbox_cls=FakeSandbox,
            provider=FakeProvider(),
            log_store=self.log_store if log_store == "default" else log_store,
        )

    def run_tests(self, command: str = "npm test") -> Awaitable[TestRunResult]:
        return self.env.run(
            self.activities.run_tests, RunTestsRequest("sbx-1", RepoTarget("acme/app", command))
        )

    def only_row(self) -> sqlite3.Row:
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        (row,) = conn.execute("SELECT * FROM test_runs").fetchall()
        return row

    def log_lines(self, row: sqlite3.Row) -> list[tuple[str, str]]:
        self.assertTrue(row["log_path"].endswith(".jsonl.gz"))
        with gzip.open(row["log_path"], "rt", encoding="utf-8") as f:
            return [(e["level"], e["text"]) for e in map(json.loads, f.read().splitlines())]

    async def test_run_tests_grava_round(self) -> None:
        await self.env.run(
            self.activities.run_tests,
            RunTestsRequest("sbx-1", RepoTarget("acme/app", "npm test"), round=3),
        )
        self.assertEqual(self.only_row()["round"], 3)

    async def test_run_tests_red_records_run(self) -> None:
        FakeSandbox.instance.commands.fail = {
            "npm test": ("FAILED t.py::a - boom\nFAILED t.py::b\n", "E boom\n", 1)
        }
        result = await self.run_tests()
        self.assertEqual(
            result,
            TestRunResult(
                False,
                "FAILED t.py::a - boom\nFAILED t.py::b\nE boom\n",
                ("t.py::a", "t.py::b"),
                failure_signature("FAILED t.py::a - boom\nFAILED t.py::b\n\nE boom\n"),
            ),
        )
        row = self.only_row()
        self.assertEqual(
            (row["status"], row["exit_code"], row["failing_count"], row["command"]),
            ("failed", 1, 2, "npm test"),
        )
        self.assertTrue(row["failure_summary"].startswith("t.py::a: "))
        self.assertGreaterEqual(row["duration_s"], 0)
        lines = self.log_lines(row)
        self.assertEqual(lines[0], ("RUN", "npm test"))
        self.assertEqual(
            [text for _, text in lines[1:-1]],
            ["FAILED t.py::a - boom", "FAILED t.py::b", "E boom"],
        )
        level, text = lines[-1]
        self.assertEqual(level, "ERROR")
        self.assertRegex(text, r"^Tests failed · exit 1 · 2 failing · \d+\.\ds$")

    async def test_run_tests_green_records_passed(self) -> None:
        FakeSandbox.instance.commands.stdout = "5 passed\n"
        self.assertEqual(await self.run_tests(), TestRunResult(True, "5 passed\n"))
        row = self.only_row()
        self.assertEqual((row["status"], row["exit_code"]), ("passed", 0))
        self.assertIsNone(row["failing_count"])
        lines = self.log_lines(row)
        self.assertEqual(lines[1], ("INFO", "5 passed"))
        self.assertEqual(lines[-1][0], "INFO")
        self.assertTrue(lines[-1][1].startswith("Tests passed · "))

    async def test_run_tests_timeout_records_timeout(self) -> None:
        def time_out(cmd: str) -> None:
            raise TimeoutException("context deadline exceeded")

        FakeSandbox.instance.commands.on_run = time_out
        result = await self.run_tests()
        self.assertFalse(result.passed)
        row = self.only_row()
        self.assertEqual((row["status"], row["failure_summary"]), ("timeout", "timeout de 10 min"))
        self.assertEqual(self.log_lines(row)[-1], ("ERROR", "Tests timed out after 10 min"))

    async def test_run_tests_huge_output_truncated(self) -> None:
        FakeSandbox.instance.commands.stdout = "".join(f"line {i}\n" for i in range(5000))
        await self.run_tests()
        lines = self.log_lines(self.only_row())
        self.assertEqual(len(lines), 1 + 3000 + 1 + 1000 + 1)
        self.assertEqual(lines[3001], ("WARN", "… 1000 lines omitted"))
        self.assertEqual(lines[-2], ("INFO", "line 4999"))

    async def test_run_tests_cancelled_records_interrupted(self) -> None:
        async def hook(cmd: str) -> None:
            raise asyncio.CancelledError()

        FakeSandbox.instance.commands.hook = hook
        with self.assertRaises(asyncio.CancelledError):
            await self.run_tests()
        row = self.only_row()
        self.assertEqual(row["status"], "interrupted")
        level, text = self.log_lines(row)[-1]
        self.assertEqual(level, "WARN")
        self.assertTrue(text.startswith("Tests interrupted · "))

    async def test_run_tests_stderr_reaches_log(self) -> None:
        FakeSandbox.instance.commands.fail = {"npm test": ("out\n", "warn on stderr\n", 1)}
        await self.run_tests()
        texts = [text for _, text in self.log_lines(self.only_row())]
        self.assertIn("warn on stderr", texts)

    async def test_run_tests_feed_exception_does_not_fail_command(self) -> None:
        FakeSandbox.instance.commands.stdout = "5 passed\n"
        with (
            mock.patch.object(TestOutputLog, "feed", side_effect=RuntimeError("boom")),
            self.assertLogs("temporalio.activity", "WARNING"),
        ):
            result = await self.run_tests()
        self.assertEqual(result, TestRunResult(True, "5 passed\n"))
        self.assertEqual(self.only_row()["status"], "passed")


    async def test_run_tests_without_log_dir_records_nothing(self) -> None:
        self.activities = self.make(log_dir=None)
        FakeSandbox.instance.commands.stdout = "5 passed\n"
        self.assertEqual(await self.run_tests(), TestRunResult(True, "5 passed\n"))
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT * FROM test_runs").fetchall(), [])
        self.assertFalse(self.log_dir.exists())

    async def test_run_tests_second_cancel_during_finish_still_records_status(self) -> None:
        async def hook(cmd: str) -> None:
            raise asyncio.CancelledError()

        FakeSandbox.instance.commands.hook = hook
        entered, release = threading.Event(), threading.Event()
        original = SessionLogWriter.close

        def slow_close(writer: SessionLogWriter) -> Any:
            entered.set()
            release.wait(5)
            return original(writer)

        with mock.patch.object(SessionLogWriter, "close", slow_close):
            task = asyncio.create_task(self.run_tests())
            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
            task.cancel()
            await asyncio.sleep(0)
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(self.only_row()["status"], "interrupted")

    async def test_run_tests_log_failure_does_not_change_result(self) -> None:
        blocker = self.tmp / "arquivo"
        blocker.write_text("")
        self.activities = self.make(log_dir=str(blocker))
        FakeSandbox.instance.commands.fail = {"npm test": ("FAILED t.py::a\n", "", 1)}
        with (
            mock.patch.object(
                self.log_store, "start_test_run", side_effect=sqlite3.OperationalError("locked")
            ),
            mock.patch.object(
                self.log_store, "finish_test_run", side_effect=sqlite3.OperationalError("locked")
            ),
            self.assertLogs("software_factory.orchestration.session_log", "WARNING"),
            self.assertLogs("temporalio.activity", "WARNING") as logs,
        ):
            result = await self.run_tests()
        self.assertEqual(result.failed_tests, ("t.py::a",))
        self.assertEqual(len(logs.records), 2)


if __name__ == "__main__":
    unittest.main()
