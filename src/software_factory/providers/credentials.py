"""Tipos de credencial dos provedores de IA e as credenciais vindas do ambiente (stdlib apenas)."""

import os
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path


class CredentialKind(StrEnum):
    API_KEY = "api_key"
    ACCOUNT = "account"


class CredentialSource(StrEnum):
    ENV = "env"
    STORE = "store"


@dataclass(frozen=True)
class Credential:
    """Credencial resolvida de um provedor.

    `value` é o segredo. Exceção: para codex `account` vindo do env (`ENV`) é o **caminho** do
    `CODEX_AUTH_FILE`; vindo do banco (`STORE`) é o conteúdo do `auth.json`.
    """

    provider: str
    kind: CredentialKind
    source: CredentialSource
    value: str = field(repr=False)
    expires_at: datetime | None = None  # o env não tem data


@dataclass(frozen=True)
class EnvCredentials:
    """Credenciais definidas no ambiente do worker. Todas opcionais: podem vir do banco."""

    anthropic_api_key: str | None = field(default=None, repr=False)
    claude_code_oauth_token: str | None = field(default=None, repr=False)
    codex_api_key: str | None = field(default=None, repr=False)
    codex_auth_file: str | None = None

    def __post_init__(self) -> None:
        if self.anthropic_api_key and self.claude_code_oauth_token:
            raise RuntimeError("defina no máximo uma de ANTHROPIC_API_KEY ou CLAUDE_CODE_OAUTH_TOKEN")
        if self.codex_api_key and self.codex_auth_file:
            raise RuntimeError("defina no máximo uma de CODEX_API_KEY ou CODEX_AUTH_FILE")
        if not self.codex_auth_file:
            return
        auth = Path(self.codex_auth_file)
        if not auth.is_file():
            raise RuntimeError(f"CODEX_AUTH_FILE não encontrado: {self.codex_auth_file}")
        # O refresh token é de uso único: se a renovação der certo na OpenAI e a gravação
        # local falhar, a conta fica sem login. Falha cedo, antes de qualquer sessão.
        if not (os.access(auth, os.R_OK | os.W_OK) and os.access(auth.parent, os.W_OK)):
            raise RuntimeError(
                f"CODEX_AUTH_FILE e o diretório dele precisam ser graváveis: {self.codex_auth_file}"
            )

    @classmethod
    def from_env(cls) -> "EnvCredentials":
        return cls(
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
            claude_code_oauth_token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or None,
            codex_api_key=os.environ.get("CODEX_API_KEY") or None,
            codex_auth_file=os.environ.get("CODEX_AUTH_FILE") or None,
        )

    def for_provider(self, provider: str) -> Credential | None:
        if provider == "claude":
            if self.anthropic_api_key:
                return Credential(
                    "claude", CredentialKind.API_KEY, CredentialSource.ENV, self.anthropic_api_key
                )
            if self.claude_code_oauth_token:
                return Credential(
                    "claude",
                    CredentialKind.ACCOUNT,
                    CredentialSource.ENV,
                    self.claude_code_oauth_token,
                )
        elif provider == "codex":
            if self.codex_api_key:
                return Credential(
                    "codex", CredentialKind.API_KEY, CredentialSource.ENV, self.codex_api_key
                )
            if self.codex_auth_file:
                return Credential(
                    "codex", CredentialKind.ACCOUNT, CredentialSource.ENV, self.codex_auth_file
                )
        return None

    def var_name(self, provider: str) -> str | None:
        """Nome (nunca o valor) da variável que `for_provider` usa, com a mesma precedência."""
        if provider == "claude":
            if self.anthropic_api_key:
                return "ANTHROPIC_API_KEY"
            if self.claude_code_oauth_token:
                return "CLAUDE_CODE_OAUTH_TOKEN"
        elif provider == "codex":
            if self.codex_api_key:
                return "CODEX_API_KEY"
            if self.codex_auth_file:
                return "CODEX_AUTH_FILE"
        return None

    def manages(self, provider: str) -> bool:
        """O ambiente tem alguma variável do provedor: o banco é ignorado para ele."""
        return self.for_provider(provider) is not None
