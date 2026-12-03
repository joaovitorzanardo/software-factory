"""Escolha do provedor de IA e das credenciais: o ambiente vence o banco."""

from pathlib import Path

from software_factory.providers.base import AIProvider, not_configured_error
from software_factory.providers.claude_code import ClaudeCodeProvider
from software_factory.providers.codex import CodexProvider
from software_factory.providers.codex_auth import (
    CodexAuthFile,
    StoredCodexAuth,
    validate_codex_account,
)
from software_factory.providers.config_store import (
    MasterKeyMissing,
    ProviderConfig,
    ProviderStore,
)
from software_factory.providers.credentials import (
    Credential,
    CredentialKind,
    CredentialSource,
    EnvCredentials,
)
from software_factory.providers.secrets import SecretDecryptError

_ENV_VARS = {
    "claude": "ANTHROPIC_API_KEY ou CLAUDE_CODE_OAUTH_TOKEN",
    "codex": "CODEX_API_KEY ou CODEX_AUTH_FILE",
}


# Motivos de uma credencial gravada no banco que não pode ser lida.
MASTER_KEY_MISSING = "credencial no banco, mas FACTORY_CREDENTIALS_KEY não definida"
UNDECRYPTABLE = "FACTORY_CREDENTIALS_KEY não decifra a credencial"


class EnvManagedCredential(Exception):
    """A credencial do provedor vem do ambiente: somente leitura."""


class ProviderRegistry:
    def __init__(
        self,
        credentials: EnvCredentials,
        store: ProviderStore,
        repo_dir: str,
        codex_model: str,
    ) -> None:
        self.credentials = credentials
        self.store = store
        self.repo_dir = repo_dir
        self.codex_model = codex_model
        # Um de cada por registry: o lock que serializa a renovação do token é por instância.
        env_codex = credentials.for_provider("codex")
        self._auth_file = (
            CodexAuthFile(Path(env_codex.value))
            if env_codex and env_codex.kind is CredentialKind.ACCOUNT
            else None
        )
        self._stored_auth = StoredCodexAuth(store)

    def config(self) -> ProviderConfig:
        return self.store.get_config()

    def save_config(self, config: ProviderConfig) -> None:
        self.store.save_config(config)

    def credential(self, provider: str) -> Credential | None:
        env = self.credentials.for_provider(provider)
        if env is not None:
            return env
        stored = self.store.get_credential(provider)
        if stored is None:
            return None
        return Credential(provider, stored.kind, CredentialSource.STORE, stored.value)

    def _refuse_env(self, provider: str) -> None:
        if self.credentials.manages(provider):
            raise EnvManagedCredential(
                f"a credencial de {provider} vem do ambiente ({_ENV_VARS[provider]}): "
                "remova a variável para gerenciá-la pelo banco"
            )

    def set_credential(self, provider: str, kind: CredentialKind, value: str) -> None:
        self._refuse_env(provider)
        if provider == "codex" and kind is CredentialKind.ACCOUNT:
            validate_codex_account(value)
        self.store.set_credential(provider, kind, value)

    def delete_credential(self, provider: str) -> bool:
        self._refuse_env(provider)
        return self.store.delete_credential(provider)

    def build(self, provider: str) -> AIProvider:
        try:
            credential = self.credential(provider)
        except MasterKeyMissing:
            raise not_configured_error(provider, MASTER_KEY_MISSING) from None
        except SecretDecryptError:
            raise not_configured_error(provider, UNDECRYPTABLE) from None
        if credential is None:
            raise not_configured_error(
                provider,
                f"sem credencial: defina {_ENV_VARS[provider]} no ambiente "
                "ou com software-factory-providers set-credential",
            )
        if provider == "claude":
            name = (
                "ANTHROPIC_API_KEY"
                if credential.kind is CredentialKind.API_KEY
                else "CLAUDE_CODE_OAUTH_TOKEN"
            )
            return ClaudeCodeProvider({name: credential.value}, self.repo_dir)
        if credential.kind is CredentialKind.API_KEY:
            return CodexProvider(
                model=self.codex_model, repo_dir=self.repo_dir, api_key=credential.value
            )
        auth = self._auth_file if credential.source is CredentialSource.ENV else self._stored_auth
        return CodexProvider(model=self.codex_model, repo_dir=self.repo_dir, auth=auth)

    def resolve(self) -> AIProvider:
        return self.build(self.config().primary)
