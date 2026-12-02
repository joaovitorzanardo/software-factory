import os
from dataclasses import dataclass, field
from pathlib import Path

from software_factory.notify.email import EmailSettings

DEFAULT_TRIGGER_LABELS = frozenset({"feature", "bug"})
DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
DEFAULT_TASK_QUEUE = "software-factory"


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} não definida")
    return value


PROVIDERS = frozenset({"claude", "codex"})
_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


def _bool_env(name: str, default: bool) -> bool:
    """Booleano do ambiente; valor fora de true/false/1/0/yes/no/on/off falha na inicialização."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise RuntimeError(f"{name} inválida: {raw!r} (use true ou false)")


def _read_private_key(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError as error:
        raise RuntimeError(f"GITHUB_APP_PRIVATE_KEY_PATH ilegível: {error}") from error


@dataclass(frozen=True)
class Settings:
    linear_webhook_secret: str
    host: str = "0.0.0.0"
    port: int = 8000
    trigger_labels: frozenset[str] = field(default=DEFAULT_TRIGGER_LABELS)
    temporal_address: str = DEFAULT_TEMPORAL_ADDRESS
    task_queue: str = DEFAULT_TASK_QUEUE

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            linear_webhook_secret=_required("LINEAR_WEBHOOK_SECRET"),
            host=os.environ.get("HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8000")),
            temporal_address=os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS),
            task_queue=os.environ.get("TASK_QUEUE", DEFAULT_TASK_QUEUE),
        )


@dataclass(frozen=True)
class FactorySettings:
    """Configuração do worker: sandbox E2B, Claude Code, GitHub e Linear (o repo vem da issue)."""

    e2b_api_key: str
    # GitHub App: id e conteúdo PEM da private key (lido de GITHUB_APP_PRIVATE_KEY_PATH).
    github_app_id: str
    github_app_private_key: str = field(repr=False)
    # Personal API key do Linear: muda o status da issue.
    linear_api_key: str
    # Auth do Claude Code no sandbox: exatamente uma das duas (API ou assinatura).
    anthropic_api_key: str | None = None
    claude_code_oauth_token: str | None = None
    temporal_address: str = DEFAULT_TEMPORAL_ADDRESS
    task_queue: str = DEFAULT_TASK_QUEUE
    e2b_template: str = "claude"
    # SMTP do aviso de 80% da sessão do Claude; None = aviso desligado (sem SMTP_HOST).
    alert_email: EmailSettings | None = None
    # SQLite com o uso de tokens por sessão do Claude.
    token_usage_db: str = "token_usage.db"
    # Review aprovada com arquivo sensível pergunta no Linear antes do merge. Vem só do ambiente
    # do worker (nunca do repo alvo), para uma PR não conseguir desligar.
    confirm_sensitive_files: bool = True
    # Provedor de IA do worker: "claude" (Claude Code) ou "codex" (Codex CLI).
    provider: str = "claude"
    # Auth do Codex: exatamente uma das duas (API key ou auth.json da conta ChatGPT).
    codex_api_key: str | None = field(default=None, repr=False)
    codex_auth_file: str | None = None
    codex_model: str = "gpt-6.2-sol"

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise RuntimeError(
                f"FACTORY_PROVIDER inválida: {self.provider!r} (use {' ou '.join(sorted(PROVIDERS))})"
            )
        if self.provider == "claude":
            if bool(self.anthropic_api_key) == bool(self.claude_code_oauth_token):
                raise RuntimeError(
                    "defina exatamente uma de ANTHROPIC_API_KEY ou CLAUDE_CODE_OAUTH_TOKEN"
                )
            return
        if bool(self.codex_api_key) == bool(self.codex_auth_file):
            raise RuntimeError("defina exatamente uma de CODEX_API_KEY ou CODEX_AUTH_FILE")
        if self.codex_auth_file and not Path(self.codex_auth_file).is_file():
            raise RuntimeError(f"CODEX_AUTH_FILE não encontrado: {self.codex_auth_file}")
        if self.codex_auth_file:
            # O refresh token é de uso único: se a renovação der certo na OpenAI e a gravação
            # local falhar, a conta fica sem login. Falha cedo, antes de qualquer sessão.
            auth = Path(self.codex_auth_file)
            if not (os.access(auth, os.R_OK | os.W_OK) and os.access(auth.parent, os.W_OK)):
                raise RuntimeError(
                    f"CODEX_AUTH_FILE e o diretório dele precisam ser graváveis: {self.codex_auth_file}"
                )

    @property
    def claude_auth_env(self) -> dict[str, str]:
        if self.anthropic_api_key:
            return {"ANTHROPIC_API_KEY": self.anthropic_api_key}
        return {"CLAUDE_CODE_OAUTH_TOKEN": self.claude_code_oauth_token or ""}

    @classmethod
    def from_env(cls) -> "FactorySettings":
        return cls(
            e2b_api_key=_required("E2B_API_KEY"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
            claude_code_oauth_token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or None,
            github_app_id=_required("GITHUB_APP_ID"),
            github_app_private_key=_read_private_key(_required("GITHUB_APP_PRIVATE_KEY_PATH")),
            linear_api_key=_required("LINEAR_API_KEY"),
            temporal_address=os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS),
            task_queue=os.environ.get("TASK_QUEUE", DEFAULT_TASK_QUEUE),
            e2b_template=os.environ.get("E2B_TEMPLATE", "claude"),
            alert_email=EmailSettings.from_env(),
            token_usage_db=os.environ.get("TOKEN_USAGE_DB", "token_usage.db"),
            confirm_sensitive_files=_bool_env("FACTORY_CONFIRM_SENSITIVE_FILES", True),
            provider=os.environ.get("FACTORY_PROVIDER", "claude"),
            codex_api_key=os.environ.get("CODEX_API_KEY") or None,
            codex_auth_file=os.environ.get("CODEX_AUTH_FILE") or None,
            codex_model=os.environ.get("CODEX_MODEL", "gpt-6.2-sol"),
        )
