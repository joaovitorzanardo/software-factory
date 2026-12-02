"""Helpers de teste para o ProviderRegistry."""

import atexit
import shutil
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

from software_factory.config import FactorySettings
from software_factory.providers.config_store import ProviderStore
from software_factory.providers.registry import ProviderRegistry

TEST_KEY = Fernet.generate_key().decode()


def registry_for(settings: FactorySettings) -> ProviderRegistry:
    """Registry com banco temporário (apagado ao fim do processo) e a chave do `settings`."""
    directory = tempfile.mkdtemp(prefix="providers-test-")
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    store = ProviderStore(str(Path(directory) / "providers.db"), settings.secret_box())
    return ProviderRegistry(settings.credentials, store, "/home/user/repo", settings.codex_model)

