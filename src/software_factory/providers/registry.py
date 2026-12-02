"""Escolha do provedor de IA do worker (stub: reescrito na Task 6)."""

from pathlib import Path

from software_factory.config import FactorySettings
from software_factory.providers.base import AIProvider
from software_factory.providers.claude_code import ClaudeCodeProvider
from software_factory.providers.codex import CodexProvider
from software_factory.providers.codex_auth import CodexAuthFile
from software_factory.providers.credentials import CredentialKind


def build_provider(settings: FactorySettings, repo_dir: str) -> AIProvider:
    """Um provedor por worker: o `CodexAuthFile` (e seu lock) é criado uma única vez aqui."""
    codex = settings.credentials.for_provider("codex")
    claude = settings.credentials.for_provider("claude")
    if codex and not claude:
        auth = CodexAuthFile(Path(codex.value)) if codex.kind is CredentialKind.ACCOUNT else None
        return CodexProvider(
            model=settings.codex_model,
            repo_dir=repo_dir,
            api_key=codex.value if auth is None else None,
            auth=auth,
        )
    auth_env: dict[str, str] = {}
    if claude:
        name = "ANTHROPIC_API_KEY" if claude.kind is CredentialKind.API_KEY else "CLAUDE_CODE_OAUTH_TOKEN"
        auth_env[name] = claude.value
    return ClaudeCodeProvider(auth_env, repo_dir)
