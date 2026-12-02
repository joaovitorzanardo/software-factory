"""Interface dos provedores de IA: perfil de acesso da sessão e o que o provedor faz no sandbox."""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from software_factory.orchestration.models import SessionResult, UsageAlert
from software_factory.orchestration.token_usage import SessionUsage

# Resumo da sessão que vai para o histórico do Temporal, os prompts seguintes e o Linear.
SESSION_SUMMARY_CAP = 3000
DENIAL_PATH_CAP = 300
SECRET_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-ant-[A-Za-z0-9_-]{10,}"
    r"|lin_(?:api|oauth)_[A-Za-z0-9]{20,}|e2b_[A-Za-z0-9]{20,}"
    r"|(?<=://)[^/\s:@]+:[^/\s@]+(?=@))"
)


class Tool(StrEnum):
    """Ferramentas que uma sessão pode ganhar (só leitura) ou perder (escrita), além de ler/buscar."""

    EDIT = "edit"
    WRITE = "write"
    SHELL = "shell"


@dataclass(frozen=True)
class Access:
    """Perfil de permissão da sessão, independente do provedor."""

    writes_code: bool  # True: sessão que escreve código
    extra_tools: tuple[Tool, ...] = ()  # só leitura: ferramentas além de ler/buscar/skills, na ordem
    editable_file: str | None = None  # só leitura: caminho absoluto do único arquivo editável
    disallowed_tools: tuple[Tool, ...] = ()  # escrita: ferramentas tiradas

    def __post_init__(self) -> None:
        if self.writes_code and (self.extra_tools or self.editable_file):
            raise ValueError("sessão de escrita não leva extra_tools nem editable_file")
        if not self.writes_code and self.disallowed_tools:
            raise ValueError("sessão só leitura não leva disallowed_tools")


def read_only(*extra: Tool, editable_file: str | None = None) -> Access:
    return Access(writes_code=False, extra_tools=extra, editable_file=editable_file)


def write(*, disallowed: tuple[Tool, ...] = ()) -> Access:
    return Access(writes_code=True, disallowed_tools=disallowed)


class SessionMeter(Protocol):
    def feed(self, chunk: str) -> None: ...

    def usage(self) -> SessionUsage | None: ...


class UsageMonitor(Protocol):
    def feed(self, chunk: str) -> list[UsageAlert]: ...


class AIProvider(Protocol):
    """Provedor que roda uma sessão de IA headless no sandbox.

    `parse_result` e `parse_session_result` levantam `ApplicationError` quando a sessão falha: são
    o ponto onde o provedor transforma o stream num erro (a PER-20 vai levantar ali o erro de
    limite de uso). `stop_session` encerra o processo da sessão no sandbox (checkpoint da PER-19).
    """

    skills_dir: str

    def sandbox_env(self) -> dict[str, str]: ...

    def command(self, prompt_path: str, access: Access) -> str: ...

    async def install_skills(self, sandbox: Any) -> None: ...

    def token_meter(self) -> SessionMeter: ...

    def usage_monitor(self, source: str) -> UsageMonitor: ...

    def parse_result(self, stdout: str) -> str: ...

    def parse_session_result(self, stdout: str) -> SessionResult: ...

    async def stop_session(self, sandbox: Any) -> None: ...


def redact(text: str) -> str:
    """Troca por `[redigido]` o que parece token (GitHub, Anthropic, Linear, E2B, URL com
    credencial): o resumo da sessão vai para o histórico do Temporal e para o Linear."""
    return SECRET_RE.sub("[redigido]", text)
