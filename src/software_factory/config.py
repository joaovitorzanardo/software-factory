import math
import os
from dataclasses import dataclass, field
from pathlib import Path

from software_factory.notify.email import EmailSettings
from software_factory.orchestration.models import SplitLimits, StageBudget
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


def _float_env(name: str, default: float, maximum: float | None = None) -> float:
    """Número >= 0 (e <= `maximum`) do ambiente; valor inválido falha na inicialização."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        value = -1.0
    # `not (value >= 0)` também barra NaN.
    if not (value >= 0) or math.isinf(value) or (maximum is not None and value > maximum):
        limit = f" e <= {maximum:g}" if maximum is not None else ""
        raise RuntimeError(f"{name} inválida: {raw!r} (use um número >= 0{limit})")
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


def default_log_dir(token_usage_db: str) -> str:
    """Default de FACTORY_LOG_DIR, igual no worker e na `api`: `session-logs/` ao lado do banco."""
    return str(Path(token_usage_db).resolve().parent / "session-logs")


@dataclass(frozen=True)
class Settings:
    linear_webhook_secret: str
    host: str = "0.0.0.0"
    port: int = 8000
    # Interface e porta do app privado (/api/*, UI): só local por padrão, fora do túnel.
    ui_host: str = "127.0.0.1"
    ui_port: int = 8001
    # UI_DIST_DIR: build do `vite build` servido pelo app privado; sem ele, só /api/*.
    ui_dist_dir: str = "frontend/dist"
    trigger_labels: frozenset[str] = field(default=DEFAULT_TRIGGER_LABELS)
    temporal_address: str = DEFAULT_TEMPORAL_ADDRESS
    task_queue: str = DEFAULT_TASK_QUEUE
    # FACTORY_API_TOKEN: liga o app privado (UI_PORT: /api/*, UI e login); None = app privado desligado.
    api_token: str | None = field(default=None, repr=False)
    credentials_key: str | None = field(default=None, repr=False)
    token_usage_db: str = "token_usage.db"
    # FACTORY_LOG_DIR: logs das sessões que a UI lê (`orchestration/log_reader.py`).
    log_dir: str = "session-logs"
    # TEMPORAL_UI_URL: base dos links para o Temporal UI na API de leitura da UI (PER-29).
    temporal_ui_url: str = "http://localhost:8233"
    # LINEAR_API_KEY (opcional na `api`): liga o "Up next" da API da UI (PER-29), só leitura.
    linear_api_key: str | None = field(default=None, repr=False)
    codex_model: str = "gpt-6.2-sol"
    # Modelo por tipo de sessão (CLAUDE_MODELS/CODEX_MODELS); tipo fora do mapa = padrão.
    claude_models: dict[SessionKind, str] = field(default_factory=dict)
    codex_models: dict[SessionKind, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.ui_port == self.port:
            raise RuntimeError("UI_PORT igual a PORT: a API privada precisa de outra porta")
        if self.api_token is not None and len(self.api_token) < MIN_API_TOKEN_LENGTH:
            raise RuntimeError(
                f"FACTORY_API_TOKEN curta: use {MIN_API_TOKEN_LENGTH}+ caracteres"
            )
        _check_credentials_key(self.credentials_key)

    @classmethod
    def from_env(cls) -> "Settings":
        token_usage_db = os.environ.get("TOKEN_USAGE_DB", "token_usage.db")
        return cls(
            linear_webhook_secret=_required("LINEAR_WEBHOOK_SECRET"),
            host=os.environ.get("HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8000")),
            ui_host=os.environ.get("UI_HOST", "127.0.0.1"),
            ui_port=int(os.environ.get("UI_PORT", "8001")),
            ui_dist_dir=os.environ.get("UI_DIST_DIR", "frontend/dist"),
            temporal_address=os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS),
            task_queue=os.environ.get("TASK_QUEUE", DEFAULT_TASK_QUEUE),
            api_token=os.environ.get("FACTORY_API_TOKEN") or None,
            credentials_key=os.environ.get("FACTORY_CREDENTIALS_KEY") or None,
            token_usage_db=token_usage_db,
            log_dir=os.environ.get("FACTORY_LOG_DIR") or default_log_dir(token_usage_db),
            temporal_ui_url=os.environ.get("TEMPORAL_UI_URL") or "http://localhost:8233",
            linear_api_key=os.environ.get("LINEAR_API_KEY") or None,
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
    # FACTORY_LOG_DIR (PER-25): log ao vivo de cada sessão de IA; None desliga (default dos testes).
    log_dir: str | None = None
    # Review aprovada com arquivo sensível pergunta no Linear antes do merge. Vem só do ambiente
    # do worker (nunca do repo alvo), para uma PR não conseguir desligar.
    confirm_sensitive_files: bool = True
    # Plano com mais tarefas ou arquivos que isto propõe dividir a issue (PER-50); 0 desliga.
    split_limits: SplitLimits = SplitLimits(8, 20)
    # FACTORY_BUDGET_* (PER-49): US$ por etapa e fatia da janela de 5h; 0 desliga cada limite.
    budget: StageBudget = StageBudget(1.0, 2.0, 5.0, 0.5)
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
        token_usage_db = os.environ.get("TOKEN_USAGE_DB", "token_usage.db")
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
            token_usage_db=token_usage_db,
            log_dir=os.environ.get("FACTORY_LOG_DIR") or default_log_dir(token_usage_db),
            confirm_sensitive_files=_bool_env("FACTORY_CONFIRM_SENSITIVE_FILES", True),
            split_limits=SplitLimits(
                max_tasks=_int_env("FACTORY_SPLIT_MAX_TASKS", 8),
                max_files=_int_env("FACTORY_SPLIT_MAX_FILES", 20),
            ),
            budget=StageBudget(
                plan_usd=_float_env("FACTORY_BUDGET_PLAN_USD", 1.0),
                implement_usd=_float_env("FACTORY_BUDGET_IMPLEMENT_USD", 2.0),
                review_usd=_float_env("FACTORY_BUDGET_REVIEW_USD", 5.0),
                window_share=_float_env("FACTORY_BUDGET_WINDOW_PERCENT", 50.0, maximum=100.0)
                / 100,
            ),
            codex_model=os.environ.get("CODEX_MODEL", "gpt-6.2-sol"),
            claude_models=parse_model_map("CLAUDE_MODELS", os.environ.get("CLAUDE_MODELS")),
            codex_models=parse_model_map("CODEX_MODELS", os.environ.get("CODEX_MODELS")),
        )
