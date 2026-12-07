"""Interface dos provedores de IA: perfil de acesso da sessão e o que o provedor faz no sandbox."""

import re
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from temporalio.exceptions import ApplicationError

import software_factory.orchestration as orchestration
from software_factory.orchestration.models import SessionResult, UsageAlert
from software_factory.orchestration.token_usage import SessionUsage

if TYPE_CHECKING:
    from software_factory.orchestration.session_log import LogEntry

# Resumo da sessão que vai para o histórico do Temporal, os prompts seguintes e o Linear.
SESSION_SUMMARY_CAP = 3000
DENIAL_PATH_CAP = 300
SECRET_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-ant-[A-Za-z0-9_-]{10,}|(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"
    r"|lin_(?:api|oauth)_[A-Za-z0-9]{20,}|e2b_[A-Za-z0-9]{20,}"
    r"|(?<=://)[^/\s:@]+:[^/\s@]+(?=@))"
)
# Tipo do ApplicationError que o provedor levanta quando a sessão bate o limite de uso da conta.
PROVIDER_USAGE_LIMIT = "ProviderUsageLimit"
# Tipo do ApplicationError quando o provedor escolhido não tem credencial utilizável.
PROVIDER_NOT_CONFIGURED = "ProviderNotConfigured"
# Intervalo da espera sem `resetsAt` (crédito zerado) e quanto tempo um limite sem `resets_at`
# bloqueia o provedor antes de ele ser testado de novo (PER-41).
CREDIT_RETRY_INTERVAL = timedelta(minutes=30)
# Skills do superpowers (writing-plans, systematic-debugging, ...) vendorizadas, sem instalar
# plugin via rede.
SKILLS_SOURCE_DIR = Path(orchestration.__file__).parent / "skills"


class Tool(StrEnum):
    """Ferramentas que uma sessão pode ganhar (só leitura) ou perder (escrita), além de ler/buscar."""

    EDIT = "edit"
    WRITE = "write"
    SHELL = "shell"


class AuthKind(StrEnum):
    """Tipo da credencial com que a sessão rodou (PER-72): assinatura (token OAuth do Claude,
    `auth.json` da conta ChatGPT do Codex) ou API key. Vai para `sessions.auth_kind`."""

    SUBSCRIPTION = "subscription"
    API_KEY = "api_key"


class SessionKind(StrEnum):
    """Tipo da sessão de IA: escolhe o modelo de cada provedor (PER-51) e vai para o registro
    da sessão (PER-45)."""

    PLAN = "plan"
    IMPLEMENT = "implement"
    ANALYZE = "analyze"
    FIX = "fix"
    LENS_CORRECTNESS = "lens_correctness"
    LENS_SECURITY = "lens_security"
    TRIAGE = "triage"
    REVIEW_FIX = "review_fix"
    RESOLVE_CONFLICTS = "resolve_conflicts"


@dataclass(frozen=True)
class Access:
    """Perfil de permissão da sessão, independente do provedor."""

    writes_code: bool  # True: sessão que escreve código
    kind: SessionKind  # tipo da sessão: escolhe o modelo em cada provedor
    extra_tools: tuple[Tool, ...] = ()  # só leitura: ferramentas além de ler/buscar/skills, na ordem
    editable_file: str | None = None  # só leitura: caminho absoluto do único arquivo editável
    disallowed_tools: tuple[Tool, ...] = ()  # escrita: ferramentas tiradas
    output_dir: str | None = None  # só leitura: diretório gravável fora do repo
    no_tools: bool = False  # sessão sem nenhuma ferramenta (triagem da review, PER-47)

    def __post_init__(self) -> None:
        if self.no_tools and (self.writes_code or self.extra_tools or self.editable_file or self.output_dir):
            raise ValueError("sessão sem ferramentas não leva writes_code, extra_tools, editable_file nem output_dir")
        if self.writes_code and (self.extra_tools or self.editable_file or self.output_dir):
            raise ValueError("sessão de escrita não leva extra_tools, editable_file nem output_dir")
        if not self.writes_code and self.disallowed_tools:
            raise ValueError("sessão só leitura não leva disallowed_tools")


def read_only(
    *extra: Tool,
    kind: SessionKind,
    editable_file: str | None = None,
    output_dir: str | None = None,
) -> Access:
    return Access(
        writes_code=False,
        kind=kind,
        extra_tools=extra,
        editable_file=editable_file,
        output_dir=output_dir,
    )


def no_tools(*, kind: SessionKind) -> Access:
    return Access(writes_code=False, kind=kind, no_tools=True)


def write(*, kind: SessionKind, disallowed: tuple[Tool, ...] = ()) -> Access:
    return Access(writes_code=True, kind=kind, disallowed_tools=disallowed)


class SessionMeter(Protocol):
    def feed(self, chunk: str) -> None: ...

    def usage(self) -> SessionUsage | None: ...


class UsageMonitor(Protocol):
    def feed(self, chunk: str) -> list[UsageAlert]: ...


class LogFormatter(Protocol):
    """Converte o stdout da sessão em linhas de log legíveis. `feed` recebe chunks (remonta as
    linhas) e devolve as `LogEntry` novas; `skills` e `outputs` são as skills usadas e os arquivos
    escritos até agora, em ordem de primeira aparição, sem repetir."""

    def feed(self, chunk: str) -> "list[LogEntry]": ...

    def skills(self) -> tuple[str, ...]: ...

    def outputs(self) -> tuple[str, ...]: ...


class AIProvider(Protocol):
    """Provedor que roda uma sessão de IA headless no sandbox.

    `parse_result` e `parse_session_result` levantam `ApplicationError` quando a sessão falha.
    `prepare_sandbox` (idempotente) instala o que a sessão precisa no sandbox. `output_path` diz
    onde a sessão grava um arquivo que o orquestrador lê (pode ficar fora do repo).
    `finish_session` devolve JSONL extra do fim da sessão para o meter e o monitor (nunca levanta)
    e `check_usage_limit` levanta `usage_limit_error` se a sessão bateu o limite da conta.
    `stop_session` encerra o processo da sessão no sandbox (checkpoint da PER-19).
    `model_for` diz o modelo do tipo de sessão (None = padrão da CLI, sem flag de modelo).
    `log_formatter` devolve um formatter novo do log legível da sessão.
    `secret_values` são só os valores de credencial do `sandbox_env` (sem caminhos como o
    `CODEX_HOME`), que a redação do log troca por `[redigido]`.
    `auth_kind` diz se a credencial é de assinatura ou API key (None = desconhecido).
    """

    name: str
    skills_dir: str
    auth_kind: AuthKind | None

    def sandbox_env(self) -> dict[str, str]: ...

    def secret_values(self) -> tuple[str, ...]: ...

    def model_for(self, kind: SessionKind) -> str | None: ...

    def command(self, prompt_path: str, access: Access) -> str: ...

    async def prepare_sandbox(self, sandbox: Any) -> None: ...

    def output_path(self, editable_file: str) -> str: ...

    async def finish_session(self, sandbox: Any, meter: SessionMeter) -> str: ...

    def check_usage_limit(self, stdout: str, log: str) -> None: ...

    def token_meter(self, kind: SessionKind) -> SessionMeter: ...

    def usage_monitor(self, source: str) -> UsageMonitor: ...

    def log_formatter(self) -> LogFormatter: ...

    def parse_result(self, stdout: str) -> str: ...

    def parse_session_result(self, stdout: str) -> SessionResult: ...

    async def stop_session(self, sandbox: Any) -> None: ...


def redact(text: str) -> str:
    """Troca por `[redigido]` o que parece token (GitHub, Anthropic, Linear, E2B, URL com
    credencial): o resumo da sessão vai para o histórico do Temporal e para o Linear."""
    return SECRET_RE.sub("[redigido]", text)


async def write_vendored_skills(sandbox: Any, dest_dir: str) -> None:
    """Copia as skills vendorizadas para `dest_dir` no sandbox."""
    for source in sorted(SKILLS_SOURCE_DIR.rglob("*")):
        if source.is_dir() or "__pycache__" in source.parts:
            continue
        relative = source.relative_to(SKILLS_SOURCE_DIR).as_posix()
        await sandbox.files.write(f"{dest_dir}/{relative}", source.read_text())


def not_configured_error(provider: str, reason: str) -> ApplicationError:
    """Sessão sem credencial utilizável: não adianta tentar de novo. `reason` nunca leva o valor."""
    return ApplicationError(
        f"provedor {provider} não configurado: {reason}",
        {"provider": provider},
        type=PROVIDER_NOT_CONFIGURED,
        non_retryable=True,
    )


class LimitReason(StrEnum):
    """Por que o provedor parou: valores gravados nos `details` do erro e em `provider_limits`."""

    FIVE_HOUR = "five_hour"
    SEVEN_DAY = "seven_day"
    API_CREDIT = "api_credit"
    UNKNOWN = "unknown"


def usage_limit_error(
    provider: str, resets_at: int | None, message: str, *, reason: LimitReason
) -> ApplicationError:
    """Erro sem retry: a conta do provedor bateu o limite de uso (`resets_at` em epoch s)."""
    return ApplicationError(
        redact(message)[:SESSION_SUMMARY_CAP],
        {"provider": provider, "resets_at": resets_at, "reason": str(reason)},
        type=PROVIDER_USAGE_LIMIT,
        non_retryable=True,
    )


@dataclass(frozen=True)
class UsageLimitInfo:
    provider: str | None
    reason: LimitReason
    resets_at: int | None


def parse_usage_limit(error: ApplicationError) -> UsageLimitInfo:
    """Os `details` de um `usage_limit_error`, tolerante a `details` vazio, malformado ou sem
    `reason` (erro gravado antes da PER-44): o que faltar vira None/`UNKNOWN`."""
    details = error.details
    info = details[0] if details and isinstance(details[0], dict) else {}
    provider = info.get("provider")
    resets_at = info.get("resets_at")
    if isinstance(resets_at, bool) or not isinstance(resets_at, int):
        resets_at = None
    try:
        reason = LimitReason(info.get("reason"))
    except ValueError:
        reason = LimitReason.UNKNOWN
    return UsageLimitInfo(provider if isinstance(provider, str) and provider else None, reason, resets_at)
