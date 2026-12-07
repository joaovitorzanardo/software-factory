"""Codex CLI como provedor de IA: `codex exec --json` headless no sandbox."""

import asyncio
import logging
import posixpath
import shlex
from collections.abc import Mapping
from typing import Any

from software_factory.orchestration.models import SessionResult
from software_factory.providers import codex_stream
from software_factory.providers.base import (
    Access,
    AuthKind,
    SessionKind,
    SessionMeter,
    Tool,
    usage_limit_error,
    write_vendored_skills,
)
from software_factory.providers.codex_auth import CodexAuth

logger = logging.getLogger(__name__)

CODEX_VERSION = "0.173.0"
CODEX_HOME = "/home/user/.codex-factory"
SKILLS_DIR = f"{CODEX_HOME}/skills"
PLAN_OUT_DIR = "/home/user/plan-out"
# Cwd da sessão sem ferramentas: fora do repo, para não carregar o AGENTS.md do código revisado.
NO_TOOLS_DIR = "/tmp"
_AUTH_PATH = f"{CODEX_HOME}/auth.json"
_INSTALL_COMMAND = (
    f"~/.local/bin/codex --version 2>/dev/null | grep -qx 'codex-cli {CODEX_VERSION}' "
    f"|| npm i -g --prefix ~/.local @openai/codex@{CODEX_VERSION}"
)
_INSTALL_TIMEOUT_S = 180
_INSTALL_ATTEMPTS = 3
_INSTALL_BACKOFF_S = 5
_ROLLOUT_TIMEOUT_S = 60
_NO_ROLLOUT = "__no_rollout__"
# `[c]` impede o padrão de casar com o próprio shell que roda o pkill.
_STOP_COMMAND = "pkill -TERM -f '[c]odex exec' || true"
_STOP_TIMEOUT_S = 60
_NETWORK = "-c sandbox_workspace_write.network_access=true"


class CodexProvider:
    name = "codex"
    skills_dir = SKILLS_DIR

    def __init__(
        self,
        *,
        model: str,
        repo_dir: str,
        api_key: str | None = None,
        auth: CodexAuth | None = None,
        models: Mapping[SessionKind, str] | None = None,
    ) -> None:
        if (api_key is None) == (auth is None):
            raise ValueError("Codex precisa de exatamente um de api_key ou auth")
        self.model = model
        self._models = dict(models or {})
        self.repo_dir = repo_dir
        self._api_key = api_key
        self._auth = auth

    @property
    def auth_kind(self) -> AuthKind:
        # O construtor garante exatamente um de api_key/auth (auth = conta ChatGPT).
        return AuthKind.API_KEY if self._api_key is not None else AuthKind.SUBSCRIPTION

    def sandbox_env(self) -> dict[str, str]:
        env = {"CODEX_HOME": CODEX_HOME}
        if self._api_key is not None:
            env["CODEX_API_KEY"] = self._api_key
        return env

    def secret_values(self) -> tuple[str, ...]:
        # O `CODEX_HOME` é caminho, não segredo; os tokens do auth.json caem no padrão de chave JSON.
        return (self._api_key,) if self._api_key is not None else ()

    def model_for(self, kind: SessionKind) -> str:
        return self._models.get(kind, self.model)

    def command(self, prompt_path: str, access: Access) -> str:
        model = shlex.quote(self.model_for(access.kind))
        cmd = f"cat {prompt_path} | codex exec --json --disable plugins -m {model}"
        if access.writes_code:
            if access.disallowed_tools:
                raise ValueError("Codex não tira ferramentas")
            return cmd + " --dangerously-bypass-approvals-and-sandbox -"
        if access.no_tools:
            # Triagem da review (PER-47): julga só o texto do prompt, sem ler o repo.
            return cmd + f" --disable shell_tool --skip-git-repo-check -C {NO_TOOLS_DIR} --sandbox read-only -"
        if access.editable_file:
            workdir = posixpath.dirname(self.output_path(access.editable_file))
            return cmd + f" --skip-git-repo-check -C {workdir} --sandbox workspace-write -"
        if access.output_dir:
            cmd += f" --skip-git-repo-check -C {access.output_dir} --sandbox workspace-write"
            if Tool.SHELL in access.extra_tools:
                cmd += f" {_NETWORK}"
            return cmd + " -"
        return cmd + " --sandbox read-only -"

    def output_path(self, editable_file: str) -> str:
        return f"{PLAN_OUT_DIR}/{posixpath.basename(editable_file)}"

    async def prepare_sandbox(self, sandbox: Any) -> None:
        await self._install(sandbox)
        await write_vendored_skills(sandbox, SKILLS_DIR)
        if self._auth is not None:
            await sandbox.files.write(_AUTH_PATH, await self._auth.current_text())
            await sandbox.commands.run(f"chmod 600 {_AUTH_PATH}")

    async def _install(self, sandbox: Any) -> None:
        """Instala o Codex; o npm falha por rede de vez em quando, então tenta de novo."""
        for attempt in range(1, _INSTALL_ATTEMPTS + 1):
            try:
                await sandbox.commands.run(_INSTALL_COMMAND, timeout=_INSTALL_TIMEOUT_S)
                return
            except Exception as exc:  # noqa: BLE001
                if attempt == _INSTALL_ATTEMPTS:
                    raise
                logger.warning(
                    "instalação do Codex falhou (%s), tentativa %d/%d",
                    type(exc).__name__,
                    attempt,
                    _INSTALL_ATTEMPTS,
                )
                await asyncio.sleep(_INSTALL_BACKOFF_S)

    async def finish_session(self, sandbox: Any, meter: SessionMeter) -> str:
        thread_id = getattr(meter, "thread_id", None)
        if not thread_id:
            return ""
        stdout = ""
        try:
            result = await sandbox.commands.run(
                f"f=$(find {CODEX_HOME}/sessions -name 'rollout-*{thread_id}.jsonl' | head -1); "
                f"""if [ -z "$f" ]; then echo {_NO_ROLLOUT}; """
                f"""else grep -hE '"(token_count|turn_context)"' "$f" || true; fi""",
                timeout=_ROLLOUT_TIMEOUT_S,
            )
            stdout = result.stdout
            if _NO_ROLLOUT in stdout:
                logger.warning("rollout do Codex não encontrado em $CODEX_HOME/sessions")
                stdout = ""
        except Exception as exc:  # noqa: BLE001 - nunca derruba a sessão; sem conteúdo no log
            logger.warning("leitura do rollout do Codex falhou (%s)", type(exc).__name__)
        if self._auth is not None:
            try:
                await self._auth.write_back(await sandbox.files.read(_AUTH_PATH))
            except Exception as exc:  # noqa: BLE001
                logger.warning("write-back do auth.json do Codex falhou (%s)", type(exc).__name__)
        return stdout

    def log_formatter(self) -> codex_stream.LogFormatter:
        return codex_stream.LogFormatter(self.repo_dir, SKILLS_DIR)

    def check_usage_limit(self, stdout: str, log: str) -> None:
        found = codex_stream.usage_limit(stdout, log)
        if found is not None:
            message, resets_at, reason = found
            raise usage_limit_error("codex", resets_at, message, reason=reason)

    def token_meter(self, kind: SessionKind) -> codex_stream.TokenMeter:
        return codex_stream.TokenMeter(self.model_for(kind))

    def usage_monitor(self, source: str) -> codex_stream.UsageWatcher:
        return codex_stream.UsageWatcher(source)

    def parse_result(self, stdout: str) -> str:
        return codex_stream.parse_result(stdout)

    def parse_session_result(self, stdout: str) -> SessionResult:
        return codex_stream.parse_session_result(stdout)

    async def stop_session(self, sandbox: Any) -> None:
        await sandbox.commands.run(_STOP_COMMAND, timeout=_STOP_TIMEOUT_S)
