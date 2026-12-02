import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from software_factory.providers.credentials import (
    Credential,
    CredentialKind,
    CredentialSource,
    EnvCredentials,
)


class TestEnvCredentials(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name, "auth.json"))
        Path(self.path).write_text("{}")

    def test_for_provider_maps_kinds(self) -> None:
        env = EnvCredentials(anthropic_api_key="a", codex_auth_file=self.path)
        self.assertEqual(
            env.for_provider("claude"),
            Credential("claude", CredentialKind.API_KEY, CredentialSource.ENV, "a"),
        )
        self.assertEqual(env.for_provider("codex").kind, CredentialKind.ACCOUNT)
        self.assertEqual(env.for_provider("codex").value, self.path)
        oauth = EnvCredentials(claude_code_oauth_token="t", codex_api_key="c")
        self.assertEqual(oauth.for_provider("claude").kind, CredentialKind.ACCOUNT)
        self.assertEqual(oauth.for_provider("codex").kind, CredentialKind.API_KEY)

    def test_manages(self) -> None:
        env = EnvCredentials(codex_api_key="c")
        self.assertTrue(env.manages("codex"))
        self.assertFalse(env.manages("claude"))

    def test_empty_string_is_unset(self) -> None:
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}, clear=True):
            self.assertIsNone(EnvCredentials.from_env().for_provider("claude"))

    def test_value_not_in_repr(self) -> None:
        self.assertNotIn("sk-secret", repr(EnvCredentials(anthropic_api_key="sk-secret")))
        cred = Credential("claude", CredentialKind.API_KEY, CredentialSource.ENV, "sk-secret")
        self.assertNotIn("sk-secret", repr(cred))
