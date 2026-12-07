"""Claude Code como provedor de IA: `claude -p` headless com stream-json no sandbox."""

import json
import shlex
from collections.abc import Mapping
from typing import Any

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import Denial, SessionResult
from software_factory.providers import claude_stream
from software_factory.providers.base import (
    DENIAL_PATH_CAP,
    SESSION_SUMMARY_CAP,
    Access,
    AuthKind,
    SessionKind,
    SessionMeter,
    Tool,
    redact,
    usage_limit_error,
    write_vendored_skills,
)

SKILLS_DIR = "/home/user/.claude/skills"
# Sessões que escrevem código: bypass, porque `--allowedTools` não libera caminhos protegidos do
# Claude Code (`.claude/`, ...) e em `-p` a escrita neles é negada. Elas já têm Bash irrestrito
# num sandbox descartável; o controle fica nos testes, na review e no merge. Em bypass o
# `--allowedTools` não restringe nada: para tirar uma ferramenta, use `--disallowedTools`.
BYPASS_PERMISSIONS = "--permission-mode bypassPermissions"
_BASE_COMMAND = "claude -p --output-format stream-json --verbose"
_READ_TOOLS = ("Read", "Grep", "Glob", "Skill")
_TOOL_NAMES = {Tool.EDIT: "Edit", Tool.WRITE: "Write", Tool.SHELL: "Bash"}
# `[c]` impede o padrão de casar com o próprio shell que roda o pkill.
_STOP_COMMAND = "pkill -TERM -f '[c]laude -p --output-format stream-json' || true"
_STOP_TIMEOUT_S = 60


def _final_result(stdout: str) -> dict[str, Any]:
    """Último evento `result` do stream-json; levanta se a sessão não terminou com sucesso."""
    result: dict[str, Any] | None = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            result = event
    if result is None:
        raise ApplicationError("Claude Code terminou sem evento result")
    if result.get("subtype") != "success" or result.get("is_error") or not result.get("result"):
        raise ApplicationError(f"Claude Code falhou: {result.get('subtype')}")
    return result


def parse_result(stdout: str) -> str:
    """Extrai o texto do evento `result` do stream-json do Claude Code."""
    return _final_result(stdout)["result"]


def _denial(entry: Any, repo_dir: str) -> Denial:
    tool = str(entry.get("tool_name") or "?") if isinstance(entry, dict) else "?"
    tool_input = entry.get("tool_input") if isinstance(entry, dict) else None
    path = None
    if isinstance(tool_input, dict):
        raw = next(
            (tool_input[k] for k in ("file_path", "notebook_path", "path") if tool_input.get(k)),
            None,
        )
        if isinstance(raw, str):
            path = raw.removeprefix(f"{repo_dir}/")[:DENIAL_PATH_CAP]
    return Denial(tool[:DENIAL_PATH_CAP], path)


def parse_session_result(stdout: str, repo_dir: str) -> SessionResult:
    """Resumo e negativas de permissão do evento `result`. A negativa vem em
    `permission_denials` mesmo com o subtipo `success` (a sessão segue e termina normalmente)."""
    result = _final_result(stdout)
    denials = result.get("permission_denials")
    denied = tuple(
        dict.fromkeys(_denial(entry, repo_dir) for entry in denials if entry)
    ) if isinstance(denials, list) else ()
    return SessionResult(redact(result["result"])[:SESSION_SUMMARY_CAP], denied)


class ClaudeCodeProvider:
    name = "claude"
    skills_dir = SKILLS_DIR

    def __init__(
        self,
        auth_env: Mapping[str, str],
        repo_dir: str,
        models: Mapping[SessionKind, str] | None = None,
    ) -> None:
        self._auth_env = dict(auth_env)
        self.repo_dir = repo_dir
        self._models = dict(models or {})

    @property
    def auth_kind(self) -> AuthKind | None:
        if "ANTHROPIC_API_KEY" in self._auth_env:
            return AuthKind.API_KEY
        if "CLAUDE_CODE_OAUTH_TOKEN" in self._auth_env:
            return AuthKind.SUBSCRIPTION
        return None

    def model_for(self, kind: SessionKind) -> str | None:
        return self._models.get(kind)

    def sandbox_env(self) -> dict[str, str]:
        return dict(self._auth_env)

    def secret_values(self) -> tuple[str, ...]:
        # O env do Claude só tem a credencial (token OAuth ou API key).
        return tuple(self._auth_env.values())

    def command(self, prompt_path: str, access: Access) -> str:
        cmd = f"cat {prompt_path} | {_BASE_COMMAND}"
        model = self.model_for(access.kind)
        if model is not None:
            cmd += f" --model {shlex.quote(model)}"
        if access.writes_code:
            cmd += f" {BYPASS_PERMISSIONS}"
            if access.disallowed_tools:
                names = ",".join(_TOOL_NAMES[t] for t in access.disallowed_tools)
                cmd += f' --disallowedTools "{names}"'
            return cmd
        if access.no_tools:
            # Triagem da review (PER-47): julga só o texto do prompt, sem ler o repo.
            return cmd + ' --tools ""'
        tools = list(_READ_TOOLS)
        if access.editable_file:
            # A regra Edit(...) cobre também a ferramenta Write. Caminho absoluto (`//`): uma
            # regra relativa segue o cwd do Bash e, depois de um `cd` do Claude, deixa de casar.
            tools.append(f"Edit(/{access.editable_file})")
        tools.extend(_TOOL_NAMES[t] for t in access.extra_tools)
        return cmd + f' --allowedTools "{",".join(tools)}"'

    async def prepare_sandbox(self, sandbox: Any) -> None:
        """Copia as skills vendorizadas para ~/.claude/skills/ do sandbox."""
        await write_vendored_skills(sandbox, SKILLS_DIR)

    def output_path(self, editable_file: str) -> str:
        return editable_file

    async def finish_session(self, sandbox: Any, meter: SessionMeter) -> str:
        return ""

    def check_usage_limit(self, stdout: str, log: str) -> None:
        """Levanta `ProviderUsageLimit` se o stream-json mostra que a conta bateu o limite."""
        found = claude_stream.usage_limit(stdout)
        if found is not None:
            message, resets_at, reason = found
            raise usage_limit_error(self.name, resets_at, message, reason=reason)

    def token_meter(self, kind: SessionKind) -> claude_stream.TokenMeter:
        # O Claude informa o modelo no evento `system/init`.
        return claude_stream.TokenMeter()

    def log_formatter(self) -> claude_stream.LogFormatter:
        return claude_stream.LogFormatter(self.repo_dir, SKILLS_DIR)

    def usage_monitor(self, source: str) -> claude_stream.UsageWatcher:
        return claude_stream.UsageWatcher(source)

    def parse_result(self, stdout: str) -> str:
        return parse_result(stdout)

    def parse_session_result(self, stdout: str) -> SessionResult:
        return parse_session_result(stdout, self.repo_dir)

    async def stop_session(self, sandbox: Any) -> None:
        await sandbox.commands.run(_STOP_COMMAND, timeout=_STOP_TIMEOUT_S)
