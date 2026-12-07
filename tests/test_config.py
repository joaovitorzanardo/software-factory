import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet

from software_factory.config import FactorySettings, Settings
from software_factory.orchestration.models import SplitLimits, StageBudget
from software_factory.providers.base import SessionKind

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

    def test_codex_model_default(self) -> None:
        self.assertEqual(self.load(ANTHROPIC_API_KEY="k").codex_model, "gpt-6.2-sol")
        self.assertEqual(self.load(CODEX_MODEL="m").codex_model, "m")

    def test_log_dir_defaults_next_to_token_db(self) -> None:
        self.assertEqual(self.load(TOKEN_USAGE_DB="/data/token_usage.db").log_dir, "/data/session-logs")
        self.assertEqual(self.load().log_dir, str(Path("token_usage.db").resolve().parent / "session-logs"))

    def test_log_dir_from_env(self) -> None:
        settings = self.load(TOKEN_USAGE_DB="/data/token_usage.db", FACTORY_LOG_DIR="/logs")
        self.assertEqual(settings.log_dir, "/logs")

    def test_split_limits_default(self) -> None:
        self.assertEqual(self.load().split_limits, SplitLimits(8, 20))

    def test_split_limits_from_env(self) -> None:
        settings = self.load(FACTORY_SPLIT_MAX_TASKS="5", FACTORY_SPLIT_MAX_FILES=" 0 ")
        self.assertEqual(settings.split_limits, SplitLimits(5, 0))

    def test_split_limits_invalid_fails(self) -> None:
        for raw in ("-1", "muitas", ""):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(RuntimeError, "FACTORY_SPLIT_MAX_TASKS"):
                    self.load(FACTORY_SPLIT_MAX_TASKS=raw)
        with self.assertRaisesRegex(RuntimeError, "FACTORY_SPLIT_MAX_FILES"):
            self.load(FACTORY_SPLIT_MAX_FILES="2.5")

    def test_budget_default(self) -> None:
        self.assertEqual(self.load().budget, StageBudget(1.0, 2.0, 5.0, 0.5))

    def test_budget_from_env(self) -> None:
        settings = self.load(
            FACTORY_BUDGET_PLAN_USD="0",
            FACTORY_BUDGET_IMPLEMENT_USD="3.5",
            FACTORY_BUDGET_REVIEW_USD=" 10 ",
            FACTORY_BUDGET_WINDOW_PERCENT="40",
        )
        self.assertEqual(settings.budget, StageBudget(0.0, 3.5, 10.0, 0.4))

    def test_budget_invalid_fails(self) -> None:
        for raw in ("abc", "-1", "101", ""):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(RuntimeError, "FACTORY_BUDGET_WINDOW_PERCENT"):
                    self.load(FACTORY_BUDGET_WINDOW_PERCENT=raw)
        for raw in ("abc", "-1", "nan", "inf"):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(RuntimeError, "FACTORY_BUDGET_REVIEW_USD"):
                    self.load(FACTORY_BUDGET_REVIEW_USD=raw)

    def test_model_maps(self) -> None:
        settings = self.load()
        self.assertEqual(settings.claude_models, {})
        self.assertEqual(settings.codex_models, {})
        settings = self.load(CLAUDE_MODELS="triage=claude-sonnet-5-5", CODEX_MODELS="plan=gpt-x")
        self.assertEqual(settings.claude_models, {SessionKind.TRIAGE: "claude-sonnet-5-5"})
        self.assertEqual(settings.codex_models, {SessionKind.PLAN: "gpt-x"})
        with self.assertRaisesRegex(RuntimeError, "CODEX_MODELS"):
            self.load(CODEX_MODELS="bogus=x")

    def test_no_credentials_is_allowed(self) -> None:
        settings = self.load()
        self.assertIsNone(settings.credentials.for_provider("claude"))
        self.assertIsNone(settings.credentials.for_provider("codex"))

    def test_factory_provider_is_rejected(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            self.load(FACTORY_PROVIDER="codex", CODEX_API_KEY="ck")
        self.assertIn("FACTORY_PROVIDER", str(ctx.exception))
        self.assertIn("software-factory-providers", str(ctx.exception))

    def test_two_claude_credentials_fail(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load(ANTHROPIC_API_KEY="k", CLAUDE_CODE_OAUTH_TOKEN="t")

    def test_two_codex_credentials_fail(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load(CODEX_API_KEY="ck", CODEX_AUTH_FILE=str(self.auth))

    @unittest.skipIf(os.geteuid() == 0, "root ignora permissões")
    def test_codex_auth_dir_must_be_writable(self) -> None:
        parent = self.auth.parent
        parent.chmod(0o500)
        self.addCleanup(parent.chmod, 0o700)
        with self.assertRaisesRegex(RuntimeError, "graváveis"):
            self.load(CODEX_AUTH_FILE=str(self.auth))
        parent.chmod(0o700)
        self.auth.chmod(0o400)
        self.addCleanup(self.auth.chmod, 0o600)
        with self.assertRaisesRegex(RuntimeError, "graváveis"):
            self.load(CODEX_AUTH_FILE=str(self.auth))

    def test_codex_auth_file_must_exist(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load(CODEX_AUTH_FILE=str(self.auth) + ".missing")
        settings = self.load(CODEX_AUTH_FILE=str(self.auth))
        self.assertEqual(settings.credentials.codex_auth_file, str(self.auth))

    def test_invalid_credentials_key_fails(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "FACTORY_CREDENTIALS_KEY"):
            self.load(FACTORY_CREDENTIALS_KEY="x")

    def test_valid_credentials_key(self) -> None:
        settings = self.load(FACTORY_CREDENTIALS_KEY=Fernet.generate_key().decode())
        self.assertIsNotNone(settings.secret_box())
        self.assertIsNone(self.load().secret_box())

    def test_key_not_in_repr(self) -> None:
        key = Fernet.generate_key().decode()
        settings = self.load(FACTORY_CREDENTIALS_KEY=key, ANTHROPIC_API_KEY="sk-secret")
        text = repr(settings)
        self.assertNotIn(key, text)
        self.assertNotIn("sk-secret", text)


class TestApiSettings(unittest.TestCase):
    def load(self, **extra: str) -> Settings:
        with mock.patch.dict(os.environ, {"LINEAR_WEBHOOK_SECRET": "s", **extra}, clear=True):
            return Settings.from_env()

    def test_log_dir_defaults_next_to_token_db(self) -> None:
        self.assertEqual(self.load(TOKEN_USAGE_DB="/data/token_usage.db").log_dir, "/data/session-logs")
        self.assertEqual(self.load().log_dir, str(Path("token_usage.db").resolve().parent / "session-logs"))

    def test_ui_port_default_e_env(self) -> None:
        default = self.load()
        self.assertEqual((default.ui_host, default.ui_port), ("127.0.0.1", 8001))
        custom = self.load(UI_HOST="0.0.0.0", UI_PORT="9001")
        self.assertEqual((custom.ui_host, custom.ui_port), ("0.0.0.0", 9001))

    def test_ui_port_igual_a_port_falha(self) -> None:
        with self.assertRaises(RuntimeError):
            Settings(linear_webhook_secret="s", port=8000, ui_port=8000)

    def test_log_dir_from_env(self) -> None:
        settings = self.load(TOKEN_USAGE_DB="/data/token_usage.db", FACTORY_LOG_DIR="/logs")
        self.assertEqual(settings.log_dir, "/logs")

    def test_temporal_ui_url(self) -> None:
        self.assertEqual(self.load().temporal_ui_url, "http://localhost:8233")
        self.assertEqual(self.load(TEMPORAL_UI_URL="http://t:8080").temporal_ui_url, "http://t:8080")

    def test_model_maps(self) -> None:
        self.assertEqual(self.load().claude_models, {})
        self.assertEqual(self.load().codex_models, {})
        self.assertEqual(
            self.load(CLAUDE_MODELS="triage=claude-sonnet-5-5").claude_models,
            {SessionKind.TRIAGE: "claude-sonnet-5-5"},
        )
        with self.assertRaisesRegex(RuntimeError, "CODEX_MODELS"):
            self.load(CODEX_MODELS="bogus=x")

    def test_api_token_optional(self) -> None:
        settings = self.load()
        self.assertIsNone(settings.api_token)
        self.assertEqual(settings.token_usage_db, "token_usage.db")

    def test_reads_api_settings(self) -> None:
        key = Fernet.generate_key().decode()
        settings = self.load(
            FACTORY_API_TOKEN="a" * 32, FACTORY_CREDENTIALS_KEY=key, TOKEN_USAGE_DB="x.db", CODEX_MODEL="m"
        )
        self.assertEqual(
            (settings.api_token, settings.credentials_key, settings.token_usage_db, settings.codex_model),
            ("a" * 32, key, "x.db", "m"),
        )

    def test_short_api_token_fails(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "FACTORY_API_TOKEN curta"):
            self.load(FACTORY_API_TOKEN="a" * 31)

    def test_invalid_credentials_key_fails(self) -> None:
        with self.assertRaises(RuntimeError):
            self.load(FACTORY_CREDENTIALS_KEY="nope")

    def test_api_token_not_in_repr(self) -> None:
        key = Fernet.generate_key().decode()
        settings = Settings(linear_webhook_secret="s", api_token="b" * 32, credentials_key=key)
        self.assertNotIn("b" * 32, repr(settings))
        self.assertNotIn(key, repr(settings))

    def test_linear_api_key(self) -> None:
        self.assertIsNone(self.load().linear_api_key)
        self.assertIsNone(self.load(LINEAR_API_KEY="").linear_api_key)
        settings = self.load(LINEAR_API_KEY="lin_api_segredo")
        self.assertEqual(settings.linear_api_key, "lin_api_segredo")
        self.assertNotIn("lin_api_segredo", repr(settings))
