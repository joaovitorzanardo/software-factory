import os
from dataclasses import dataclass, field
from pathlib import Path

from software_factory.notify.email import EmailSettings
from software_factory.orchestration.models import SplitLimits
from software_factory.providers.base import SessionKind
from software_factory.providers.credentials import EnvCredentials
from software_factory.providers.secrets import SecretBox
from software_factory.providers.session_models import parse_model_map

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


def _int_env(name: str, default: int) -> int:
    """Inteiro >= 0 do ambiente; valor inválido falha na inicialização."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        value = -1
    if value < 0:
        raise RuntimeError(f"{name} inválida: {raw!r} (use um inteiro >= 0)")
    return value


def _read_private_key(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError as error:
        raise RuntimeError(f"GITHUB_APP_PRIVATE_KEY_PATH ilegível: {error}") from error


MIN_API_TOKEN_LENGTH = 32


def _check_credentials_key(key: str | None) -> None:
    """Chave mestra inválida falha na inicialização (sem ecoar a chave)."""
    if key:
        try:
            SecretBox(key)
        except ValueError as error:
            raise RuntimeError(str(error)) from None


@dataclass(frozen=True)
class Settings:
    linear_webhook_secret: str
    host: str = "0.0.0.0"
    port: int = 8000
    trigger_labels: frozenset[str] = field(default=DEFAULT_TRIGGER_LABELS)
    temporal_address: str = DEFAULT_TEMPORAL_ADDRESS
    task_queue: str = DEFAULT_TASK_QUEUE
    # Bearer da API de provedores (/api/providers); None = rotas desligadas.
    api_token: str | None = field(default=None, repr=False)
    credentials_key: str | None = field(default=None, repr=False)
    token_usage_db: str = "token_usage.db"
    codex_model: str = "gpt-6.2-sol"
    # Modelo por tipo de sessão (CLAUDE_MODELS/CODEX_MODELS); tipo fora do mapa = padrão.
    claude_models: dict[SessionKind, str] = field(default_factory=dict)
    codex_models: dict[SessionKind, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.api_token is not None and len(self.api_token) < MIN_API_TOKEN_LENGTH:
            raise RuntimeError(
                f"FACTORY_API_TOKEN curta: use {MIN_API_TOKEN_LENGTH}+ caracteres"
            )
        _check_credentials_key(self.credentials_key)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            linear_webhook_secret=_required("LINEAR_WEBHOOK_SECRET"),
            host=os.environ.get("HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8000")),
            temporal_address=os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS),
            task_queue=os.environ.get("TASK_QUEUE", DEFAULT_TASK_QUEUE),
            api_token=os.environ.get("FACTORY_API_TOKEN") or None,
            credentials_key=os.environ.get("FACTORY_CREDENTIALS_KEY") or None,
            token_usage_db=os.environ.get("TOKEN_USAGE_DB", "token_usage.db"),
            codex_model=os.environ.get("CODEX_MODEL", "gpt-6.2-sol"),
            claude_models=parse_model_map("CLAUDE_MODELS", os.environ.get("CLAUDE_MODELS")),
            codex_models=parse_model_map("CODEX_MODELS", os.environ.get("CODEX_MODELS")),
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
    # Credenciais do ambiente (opcionais; as do banco entram quando o provedor não tem variável).
    credentials: EnvCredentials = field(default_factory=EnvCredentials)
    # Chave mestra (Fernet) que cifra as credenciais no banco; sem ela só valem as do ambiente.
    credentials_key: str | None = field(default=None, repr=False)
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
    # Plano com mais tarefas ou arquivos que isto propõe dividir a issue (PER-50); 0 desliga.
    split_limits: SplitLimits = SplitLimits(8, 20)
    codex_model: str = "gpt-6.2-sol"
    # Modelo por tipo de sessão (CLAUDE_MODELS/CODEX_MODELS); tipo fora do mapa = padrão.
    claude_models: dict[SessionKind, str] = field(default_factory=dict)
    codex_models: dict[SessionKind, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _check_credentials_key(self.credentials_key)

    def secret_box(self) -> SecretBox | None:
        return SecretBox(self.credentials_key) if self.credentials_key else None

    @classmethod
    def from_env(cls) -> "FactorySettings":
        if os.environ.get("FACTORY_PROVIDER"):
            raise RuntimeError(
                "FACTORY_PROVIDER foi removida: tire-a do ambiente e configure o provedor "
                "primário com software-factory-providers"
            )
        return cls(
            e2b_api_key=_required("E2B_API_KEY"),
            credentials=EnvCredentials.from_env(),
            credentials_key=os.environ.get("FACTORY_CREDENTIALS_KEY") or None,
            github_app_id=_required("GITHUB_APP_ID"),
            github_app_private_key=_read_private_key(_required("GITHUB_APP_PRIVATE_KEY_PATH")),
            linear_api_key=_required("LINEAR_API_KEY"),
            temporal_address=os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS),
            task_queue=os.environ.get("TASK_QUEUE", DEFAULT_TASK_QUEUE),
            e2b_template=os.environ.get("E2B_TEMPLATE", "claude"),
            alert_email=EmailSettings.from_env(),
            token_usage_db=os.environ.get("TOKEN_USAGE_DB", "token_usage.db"),
            confirm_sensitive_files=_bool_env("FACTORY_CONFIRM_SENSITIVE_FILES", True),
            split_limits=SplitLimits(
                max_tasks=_int_env("FACTORY_SPLIT_MAX_TASKS", 8),
                max_files=_int_env("FACTORY_SPLIT_MAX_FILES", 20),
            ),
            codex_model=os.environ.get("CODEX_MODEL", "gpt-6.2-sol"),
            claude_models=parse_model_map("CLAUDE_MODELS", os.environ.get("CLAUDE_MODELS")),
            codex_models=parse_model_map("CODEX_MODELS", os.environ.get("CODEX_MODELS")),
        )
