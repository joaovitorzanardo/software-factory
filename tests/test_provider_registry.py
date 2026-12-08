import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from temporalio.exceptions import ApplicationError

from software_factory.config import FactorySettings
from software_factory.providers.base import PROVIDER_NOT_CONFIGURED, SessionKind
from software_factory.providers.claude_code import ClaudeCodeProvider
from software_factory.providers.codex import CodexProvider
from software_factory.providers.codex_auth import CodexAuthFile, StoredCodexAuth
from software_factory.providers.config_store import MasterKeyMissing, ProviderConfig
from software_factory.providers.credentials import CredentialKind, CredentialSource, EnvCredentials
from software_factory.providers.registry import EnvManagedCredential, ProviderRegistry
from tests.provider_fixtures import TEST_KEY, registry_for
from tests.test_codex_auth import auth_text

SETTINGS = FactorySettings(
    e2b_api_key="e2b",
    credentials=EnvCredentials(),
    credentials_key=TEST_KEY,
    github_app_id="1",
    github_app_private_key="pem",
    linear_api_key="lin",
)


def with_env(**kwargs: str) -> FactorySettings:
    return replace(SETTINGS, credentials=EnvCredentials(**kwargs))


class TestProviderRegistry(unittest.TestCase):
    def test_default_resolves_claude_from_env(self) -> None:
        provider = registry_for(with_env(anthropic_api_key="a")).resolve()
        self.assertIsInstance(provider, ClaudeCodeProvider)
        self.assertEqual(provider.sandbox_env(), {"ANTHROPIC_API_KEY": "a"})

    def test_env_wins_over_store(self) -> None:
        reg = registry_for(with_env(claude_code_oauth_token="env"))
        reg.store.set_credential("claude", CredentialKind.API_KEY, "db")
        self.assertEqual(reg.credential("claude").source, CredentialSource.ENV)
        self.assertEqual(reg.resolve().sandbox_env(), {"CLAUDE_CODE_OAUTH_TOKEN": "env"})

    def test_store_credential_used_without_env(self) -> None:
        reg = registry_for(SETTINGS)
        reg.set_credential("claude", CredentialKind.API_KEY, "db")
        self.assertEqual(reg.credential("claude").source, CredentialSource.STORE)
        self.assertEqual(reg.resolve().sandbox_env(), {"ANTHROPIC_API_KEY": "db"})

    def test_build_passes_each_provider_its_own_map(self) -> None:
        settings = with_env(anthropic_api_key="a", codex_api_key="c")
        base = registry_for(settings)
        registry = ProviderRegistry(
            settings.credentials,
            base.store,
            "/r",
            "gpt-6.2-sol",
            claude_models={SessionKind.TRIAGE: "claude-sonnet-5-5"},
            codex_models={SessionKind.TRIAGE: "gpt-mini"},
        )
        self.assertEqual(registry.build("claude").model_for(SessionKind.TRIAGE), "claude-sonnet-5-5")
        self.assertEqual(registry.build("codex").model_for(SessionKind.TRIAGE), "gpt-mini")
        self.assertIsNone(registry.build("claude").model_for(SessionKind.PLAN))
        self.assertEqual(registry.build("codex").model_for(SessionKind.PLAN), "gpt-6.2-sol")

    def test_codex_account_gets_its_map(self) -> None:
        reg = registry_for(SETTINGS)
        reg.codex_models = {SessionKind.FIX: "gpt-mini"}
        reg.set_credential("codex", CredentialKind.ACCOUNT, auth_text(None))
        self.assertEqual(reg.build("codex").model_for(SessionKind.FIX), "gpt-mini")

    def test_codex_primary_from_store(self) -> None:
        reg = registry_for(SETTINGS)
        reg.save_config(ProviderConfig("codex"))
        reg.set_credential("codex", CredentialKind.API_KEY, "ck")
        provider = reg.resolve()
        self.assertIsInstance(provider, CodexProvider)
        self.assertEqual(provider.sandbox_env()["CODEX_API_KEY"], "ck")

    def test_codex_account_from_store_uses_single_auth(self) -> None:
        reg = registry_for(SETTINGS)
        reg.set_credential("codex", CredentialKind.ACCOUNT, auth_text(None))
        first, second = reg.build("codex"), reg.build("codex")
        self.assertIsInstance(first._auth, StoredCodexAuth)
        self.assertIs(first._auth, second._auth)

    def test_codex_account_from_env_uses_auth_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            path.write_text(auth_text(None))
            reg = registry_for(with_env(codex_auth_file=str(path)))
            first, second = reg.build("codex"), reg.build("codex")
            self.assertIsInstance(first._auth, CodexAuthFile)
            self.assertEqual(first._auth.path, path)
            self.assertIs(first._auth, second._auth)

    def test_config_change_applies_to_next_resolve(self) -> None:
        reg = registry_for(with_env(anthropic_api_key="a", codex_api_key="c"))
        self.assertIsInstance(reg.resolve(), ClaudeCodeProvider)
        reg.save_config(ProviderConfig("codex"))
        self.assertIsInstance(reg.resolve(), CodexProvider)

    def test_set_and_delete_refuse_env_managed(self) -> None:
        reg = registry_for(with_env(anthropic_api_key="a"))
        with self.assertRaises(EnvManagedCredential):
            reg.set_credential("claude", CredentialKind.API_KEY, "x")
        with self.assertRaises(EnvManagedCredential):
            reg.delete_credential("claude")

    def test_set_codex_account_validates_json(self) -> None:
        reg = registry_for(SETTINGS)
        with self.assertRaises(ValueError):
            reg.set_credential("codex", CredentialKind.ACCOUNT, "x")
        self.assertFalse(reg.store.has_credential("codex"))

    def test_delete_store_credential(self) -> None:
        reg = registry_for(SETTINGS)
        reg.set_credential("claude", CredentialKind.API_KEY, "db")
        self.assertTrue(reg.delete_credential("claude"))
        self.assertIsNone(reg.credential("claude"))

    def test_no_credential_is_not_configured(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            registry_for(SETTINGS).resolve()
        self.assertEqual(ctx.exception.type, PROVIDER_NOT_CONFIGURED)
        self.assertTrue(ctx.exception.non_retryable)

    def test_store_credential_without_key_is_not_configured(self) -> None:
        reg = registry_for(SETTINGS)
        reg.set_credential("claude", CredentialKind.API_KEY, "segredo-db")
        keyless = ProviderRegistry(
            EnvCredentials(), type(reg.store)(reg.store._path, None), "/r", "m"
        )
        with self.assertRaises(ApplicationError) as ctx:
            keyless.resolve()
        self.assertEqual(ctx.exception.type, PROVIDER_NOT_CONFIGURED)
        self.assertIn("FACTORY_CREDENTIALS_KEY", str(ctx.exception))
        self.assertNotIn("segredo-db", str(ctx.exception))

    def test_wrong_key_is_not_configured(self) -> None:
        from cryptography.fernet import Fernet

        from software_factory.providers.secrets import SecretBox

        reg = registry_for(SETTINGS)
        reg.set_credential("claude", CredentialKind.API_KEY, "segredo-db")
        other = ProviderRegistry(
            EnvCredentials(),
            type(reg.store)(reg.store._path, SecretBox(Fernet.generate_key().decode())),
            "/r",
            "m",
        )
        with self.assertRaises(ApplicationError) as ctx:
            other.resolve()
        self.assertEqual(ctx.exception.type, PROVIDER_NOT_CONFIGURED)
        self.assertNotIn("segredo-db", str(ctx.exception))

    def test_env_credential_works_without_key(self) -> None:
        settings = replace(with_env(anthropic_api_key="a"), credentials_key=None)
        self.assertIsInstance(registry_for(settings).resolve(), ClaudeCodeProvider)

    def test_credential_carries_expires_at(self) -> None:
        reg = registry_for(SETTINGS)
        when = datetime.now(UTC) + timedelta(days=1)
        reg.set_credential("claude", CredentialKind.ACCOUNT, "tok", when)
        self.assertEqual(reg.credential("claude").expires_at, when)

    def test_ensure_writable_env_raises(self) -> None:
        reg = registry_for(with_env(claude_code_oauth_token="x"))
        with self.assertRaises(EnvManagedCredential):
            reg.ensure_writable("claude")

    def test_ensure_writable_without_key_raises(self) -> None:
        reg = registry_for(replace(SETTINGS, credentials_key=None))
        with self.assertRaises(MasterKeyMissing):
            reg.ensure_writable("claude")
        registry_for(SETTINGS).ensure_writable("claude")


    def test_usable(self) -> None:
        reg = registry_for(SETTINGS)
        self.assertFalse(reg.usable("claude"))
        reg.set_credential("claude", CredentialKind.API_KEY, "db")
        self.assertTrue(reg.usable("claude"))
        keyless = ProviderRegistry(EnvCredentials(), type(reg.store)(reg.store._path, None), "/r", "m")
        self.assertFalse(keyless.usable("claude"))


if __name__ == "__main__":
    unittest.main()
