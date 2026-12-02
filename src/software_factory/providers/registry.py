"""Escolha do provedor de IA do worker (FACTORY_PROVIDER)."""

from pathlib import Path

from software_factory.config import FactorySettings
from software_factory.providers.base import AIProvider
from software_factory.providers.claude_code import ClaudeCodeProvider
from software_factory.providers.codex import CodexProvider
from software_factory.providers.codex_auth import CodexAuthFile


def build_provider(settings: FactorySettings, repo_dir: str) -> AIProvider:
    """Um provedor por worker: o `CodexAuthFile` (e seu lock) é criado uma única vez aqui."""
    if settings.provider == "codex":
        auth = CodexAuthFile(Path(settings.codex_auth_file)) if settings.codex_auth_file else None
        return CodexProvider(
            model=settings.codex_model,
            repo_dir=repo_dir,
            api_key=settings.codex_api_key,
            auth=auth,
        )
    return ClaudeCodeProvider.from_settings(settings, repo_dir)
