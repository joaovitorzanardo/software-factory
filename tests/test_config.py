import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from software_factory.config import FactorySettings

BASE = {
    "E2B_API_KEY": "e2b",
    "GITHUB_APP_ID": "1",
    "LINEAR_API_KEY": "lin",
}


class TestProviderSettings(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key = Path(tmp.name, "app.pem")
        self.key.write_text("pem")
        self.auth = Path(tmp.name, "auth.json")
        self.auth.write_text("{}")

    def load(self, **extra: str) -> FactorySettings:
        env = {**BASE, "GITHUB_APP_PRIVATE_KEY_PATH": str(self.key), **extra}
        with mock.patch.dict(os.environ, env, clear=True):
            return FactorySettings.from_env()

    def test_default_provider_is_claude(self) -> None:
        settings = self.load(ANTHROPIC_API_KEY="k")
        self.assertEqual(settings.provider, "claude")
        self.assertEqual(settings.codex_model, "gpt-6.2-sol")

    def test_claude_still_requires_one_credential(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load()

    def test_invalid_provider_fails(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            self.load(FACTORY_PROVIDER="gemini", ANTHROPIC_API_KEY="k")
        self.assertIn("FACTORY_PROVIDER", str(ctx.exception))

    def test_codex_without_claude_credentials(self) -> None:
        settings = self.load(FACTORY_PROVIDER="codex", CODEX_API_KEY="ck", CODEX_MODEL="m")
        self.assertEqual(settings.provider, "codex")
        self.assertEqual(settings.codex_api_key, "ck")
        self.assertEqual(settings.codex_model, "m")

    def test_codex_requires_exactly_one_credential(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load(FACTORY_PROVIDER="codex")
        with self.assertRaises(RuntimeError):
            self.load(
                FACTORY_PROVIDER="codex", CODEX_API_KEY="ck", CODEX_AUTH_FILE=str(self.auth)
            )

    @unittest.skipIf(os.geteuid() == 0, "root ignora permissões")
    def test_codex_auth_dir_must_be_writable(self) -> None:
        parent = self.auth.parent
        parent.chmod(0o500)
        self.addCleanup(parent.chmod, 0o700)
        with self.assertRaisesRegex(RuntimeError, "graváveis"):
            self.load(FACTORY_PROVIDER="codex", CODEX_AUTH_FILE=str(self.auth))
        parent.chmod(0o700)
        self.auth.chmod(0o400)
        self.addCleanup(self.auth.chmod, 0o600)
        with self.assertRaisesRegex(RuntimeError, "graváveis"):
            self.load(FACTORY_PROVIDER="codex", CODEX_AUTH_FILE=str(self.auth))

    def test_codex_auth_file_must_exist(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load(FACTORY_PROVIDER="codex", CODEX_AUTH_FILE=str(self.auth) + ".missing")
        settings = self.load(FACTORY_PROVIDER="codex", CODEX_AUTH_FILE=str(self.auth))
        self.assertEqual(settings.codex_auth_file, str(self.auth))
