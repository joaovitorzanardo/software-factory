import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet

from software_factory.providers.cli import main


class ProviderCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {
            "TOKEN_USAGE_DB": str(Path(self.tmp.name) / "t.db"),
            "FACTORY_CREDENTIALS_KEY": Fernet.generate_key().decode(),
        }
        patcher = mock.patch("software_factory.providers.cli.load_dotenv")
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, argv, stdin="", extra=None, drop=()):
        env = {**self.env, **(extra or {})}
        for name in drop:
            env.pop(name, None)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True):
            code = main(argv, stdin=io.StringIO(stdin), stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def test_set_config_and_show(self):
        code, _, _ = self.run_cli(
            ["set-config", "--primary", "codex", "--fallback", "claude", "--failover"]
        )
        self.assertEqual(code, 0)
        _, out, _ = self.run_cli(["show"])
        self.assertIn("primário: codex", out)
        self.assertIn("fallback: claude", out)
        self.assertIn("failover: sim", out)

    def test_set_config_without_fallback_clears_it(self):
        self.run_cli(["set-config", "--primary", "codex", "--fallback", "claude"])
        self.run_cli(["set-config", "--primary", "codex"])
        _, out, _ = self.run_cli(["show"])
        self.assertIn("fallback: —", out)

    def test_failover_without_fallback_exit_1(self):
        code, _, err = self.run_cli(["set-config", "--primary", "claude", "--failover"])
        self.assertEqual(code, 1)
        self.assertIn("fallback", err)

    def test_set_credential_from_stdin_never_shown(self):
        code, out1, err1 = self.run_cli(
            ["set-credential", "claude", "--kind", "api_key"], stdin="sk-ant-segredo\n"
        )
        self.assertEqual(code, 0)
        _, out, _ = self.run_cli(["show"])
        self.assertIn("banco", out)
        self.assertIn("api_key", out)
        for text in (out, out1, err1):
            self.assertNotIn("sk-ant-segredo", text)

    def test_show_without_key(self):
        self.run_cli(["set-credential", "claude", "--kind", "account"], stdin="tok\n")
        code, out, _ = self.run_cli(["show"], drop=["FACTORY_CREDENTIALS_KEY"])
        self.assertEqual(code, 0)
        self.assertIn("claude: tipo account, origem banco", out)

    def test_delete_credential(self):
        self.run_cli(["set-credential", "claude", "--kind", "api_key"], stdin="k\n")
        code, out, _ = self.run_cli(["delete-credential", "claude"])
        self.assertEqual(code, 0)
        self.assertIn("removida", out)
        _, out, _ = self.run_cli(["show"])
        self.assertNotIn("banco", out)

    def test_env_managed_refused(self):
        code, _, err = self.run_cli(
            ["set-credential", "claude", "--kind", "api_key"],
            stdin="x\n",
            extra={"ANTHROPIC_API_KEY": "sk-env"},
        )
        self.assertEqual(code, 1)
        self.assertNotIn("sk-env", err)

    def test_show_models(self):
        _, out, _ = self.run_cli(["show"])
        self.assertIn("claude modelos: padrão do Claude Code", out)
        self.assertIn("codex modelos: padrão gpt-6.2-sol", out)
        _, out, _ = self.run_cli(
            ["show"],
            extra={"CLAUDE_MODELS": "triage=claude-sonnet-5-5", "CODEX_MODELS": "fix=gpt-mini"},
        )
        self.assertIn("claude modelos: triage=claude-sonnet-5-5", out)
        self.assertIn("codex modelos: padrão gpt-6.2-sol, fix=gpt-mini", out)

    def test_malformed_models_exit_1(self):
        code, _, err = self.run_cli(["show"], extra={"CLAUDE_MODELS": "bogus=x"})
        self.assertEqual(code, 1)
        self.assertIn("CLAUDE_MODELS", err)

    def test_show_marks_env(self):
        _, out, _ = self.run_cli(["show"], extra={"ANTHROPIC_API_KEY": "sk-env"})
        self.assertIn("env (somente leitura)", out)
        self.assertNotIn("sk-env", out)

    def test_invalid_config_exit_1(self):
        code, _, _ = self.run_cli(["set-config", "--primary", "claude", "--fallback", "claude"])
        self.assertEqual(code, 1)

    def test_without_key_exit_1(self):
        code, _, err = self.run_cli(
            ["set-credential", "claude", "--kind", "api_key"],
            stdin="k\n",
            drop=["FACTORY_CREDENTIALS_KEY"],
        )
        self.assertEqual(code, 1)
        self.assertIn("FACTORY_CREDENTIALS_KEY", err)

    def test_unwritable_db_exit_1(self):
        code, _, err = self.run_cli(
            ["show"], extra={"TOKEN_USAGE_DB": "/nonexistent-dir-xyz/sub/t.db"}
        )
        self.assertEqual(code, 1)
        self.assertIn("erro:", err)

    def test_invalid_key_exit_1(self):
        code, _, err = self.run_cli(["show"], extra={"FACTORY_CREDENTIALS_KEY": "lixo"})
        self.assertEqual(code, 1)
        self.assertIn("FACTORY_CREDENTIALS_KEY", err)

    def test_two_env_credentials_exit_1(self):
        code, _, _ = self.run_cli(
            ["show"], extra={"ANTHROPIC_API_KEY": "a", "CLAUDE_CODE_OAUTH_TOKEN": "b"}
        )
        self.assertEqual(code, 1)
