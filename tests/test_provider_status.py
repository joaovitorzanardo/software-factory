import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_usage import WindowSample
from software_factory.providers.base import LimitReason
from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.connection_test import fingerprint
from software_factory.providers.credentials import Credential, CredentialKind, CredentialSource, EnvCredentials
from software_factory.providers.limit_store import ProviderLimit
from software_factory.providers.status import ProviderStatus, account_display, plan_label, provider_view
from software_factory.providers.test_store import ConnectionTest

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
CRED = Credential("claude", CredentialKind.API_KEY, CredentialSource.STORE, "sk-ant-api03-abcdefgh1234")
CONFIG = ProviderConfig("claude")


def test_of(credential: Credential, ok: bool, auth_error: bool = False, fp: str | None = None) -> ConnectionTest:
    return ConnectionTest(
        credential.provider, NOW, ok, auth_error, None if ok else "HTTP 401", "a@b.c", "max",
        fp or fingerprint(credential),
    )  # fmt: skip


def view(credential=CRED, credential_error=None, last_test=None, window=None, limit=None, config=CONFIG, provider="claude", managed_by_env=False, env_var=None):
    return provider_view(provider, config, credential, credential_error, managed_by_env, last_test, window, limit, NOW, env_var=env_var)


class ProviderStatusTests(unittest.TestCase):
    def test_no_credential_is_disconnected(self) -> None:
        result = view(credential=None)
        self.assertIs(result.status, ProviderStatus.DISCONNECTED)
        self.assertIsNone(result.mask)
        self.assertIsNone(result.auth_method)
        self.assertIsNone(result.error)

    def test_credential_error_is_disconnected_with_error(self) -> None:
        result = view(credential=None, credential_error="FACTORY_CREDENTIALS_KEY não definida")
        self.assertIs(result.status, ProviderStatus.DISCONNECTED)
        self.assertEqual(result.error, "FACTORY_CREDENTIALS_KEY não definida")

    def test_never_tested_is_connected(self) -> None:
        result = view()
        self.assertIs(result.status, ProviderStatus.CONNECTED)
        self.assertEqual((result.auth_method, result.credential_source, result.mask), ("api_key", "store", "••••1234"))
        self.assertEqual(result.label, "Claude Code")
        self.assertIsNone(result.last_test)

    def test_failed_auth_test_is_expired(self) -> None:
        result = view(last_test=test_of(CRED, False, True))
        self.assertIs(result.status, ProviderStatus.EXPIRED)

    def test_failed_non_auth_test_is_test_failed(self) -> None:
        result = view(last_test=test_of(CRED, False, False))
        self.assertIs(result.status, ProviderStatus.TEST_FAILED)

    def test_test_of_other_credential_is_ignored(self) -> None:
        result = view(last_test=test_of(CRED, False, True, fp="outra"))
        self.assertIs(result.status, ProviderStatus.CONNECTED)
        self.assertIsNone(result.last_test)
        self.assertIsNone(result.account)

    def test_account_and_plan_come_from_matching_test(self) -> None:
        last = test_of(CRED, True)
        result = view(last_test=last)
        self.assertEqual((result.account, result.plan), ("a@b.c", "max"))
        self.assertEqual(result.last_test, last)

    def test_window_limit_and_env_pass_through(self) -> None:
        window = WindowSample(2000, 0.1, 0.4)
        limit = ProviderLimit("claude", LimitReason.FIVE_HOUR, 2000, NOW)
        result = view(window=window, limit=limit, managed_by_env=True)
        self.assertEqual((result.window, result.limit, result.managed_by_env), (window, limit, True))

    def test_roles(self) -> None:
        config = ProviderConfig("codex", "claude", True)
        self.assertEqual(view(config=config, provider="codex").role, "primary")
        self.assertEqual(view(config=config, provider="claude").role, "fallback")
        self.assertIsNone(view(config=ProviderConfig("claude"), provider="codex", credential=None).role)

    def test_past_expires_at_is_expired_without_test(self) -> None:
        cred = replace(CRED, kind=CredentialKind.ACCOUNT, expires_at=NOW - timedelta(seconds=1))
        self.assertIs(view(credential=cred).status, ProviderStatus.EXPIRED)

    def test_future_expires_at_is_connected_and_exposed(self) -> None:
        when = NOW + timedelta(days=1)
        cred = replace(CRED, kind=CredentialKind.ACCOUNT, expires_at=when)
        result = view(credential=cred)
        self.assertIs(result.status, ProviderStatus.CONNECTED)
        self.assertEqual(result.expires_at, when)

    def test_past_expires_at_wins_over_ok_test(self) -> None:
        cred = replace(CRED, kind=CredentialKind.ACCOUNT, expires_at=NOW - timedelta(days=1))
        self.assertIs(view(credential=cred, last_test=test_of(cred, True)).status, ProviderStatus.EXPIRED)

    def test_status_reason_and_expired_at(self) -> None:
        expired = replace(CRED, expires_at=NOW - timedelta(days=1))
        r = view(credential=expired)
        self.assertEqual((r.status_reason, r.expired_at), ("credential_expired", NOW - timedelta(days=1)))
        r = view(last_test=test_of(CRED, False, True))
        self.assertEqual((r.status_reason, r.expired_at), ("test_rejected", NOW))
        r = view(last_test=test_of(CRED, False, False))
        self.assertEqual((r.status_reason, r.expired_at), ("test_failed", None))
        r = view()
        self.assertEqual((r.status_reason, r.expired_at), (None, None))
        r = view(credential=None)
        self.assertEqual((r.status_reason, r.expired_at, r.renewal), (None, None, None))

    def test_renewal(self) -> None:
        codex = Credential("codex", CredentialKind.ACCOUNT, CredentialSource.STORE, "{}")
        self.assertEqual(view(credential=codex, provider="codex").renewal, "auto")
        self.assertEqual(view(credential=replace(CRED, expires_at=NOW + timedelta(days=300))).renewal, "expires")
        self.assertIsNone(view().renewal)

    def test_account_display_and_plan_label(self) -> None:
        self.assertEqual(account_display("joao@gmail.com"), "j•••@gmail.com")
        self.assertEqual(account_display("a@x.io"), "a•••@x.io")
        self.assertEqual(account_display("Acme Org"), "Acme Org")
        self.assertEqual(account_display("@x.io"), "@x.io")
        self.assertIsNone(account_display(None))
        self.assertEqual(plan_label("max"), "Max plan")
        self.assertEqual(plan_label("plus"), "Plus plan")
        self.assertEqual(plan_label("claude_team"), "Team plan")
        self.assertIsNone(plan_label(None))
        r = view(last_test=test_of(CRED, True))  # conta "a@b.c", plano "max"
        self.assertEqual((r.account_display, r.plan_label), ("a•••@b.c", "Max plan"))
        r = view()
        self.assertEqual((r.account_display, r.plan_label), (None, None))

    def test_env_var_only_for_env_credential(self) -> None:
        env = replace(CRED, source=CredentialSource.ENV)
        self.assertEqual(view(credential=env, managed_by_env=True, env_var="ANTHROPIC_API_KEY").env_var, "ANTHROPIC_API_KEY")
        self.assertIsNone(view(env_var="ANTHROPIC_API_KEY").env_var)  # credencial do banco

    def test_var_name_follows_for_provider(self) -> None:
        self.assertEqual(EnvCredentials(anthropic_api_key="k").var_name("claude"), "ANTHROPIC_API_KEY")
        self.assertEqual(EnvCredentials(claude_code_oauth_token="tok").var_name("claude"), "CLAUDE_CODE_OAUTH_TOKEN")
        self.assertEqual(EnvCredentials(codex_api_key="k").var_name("codex"), "CODEX_API_KEY")
        self.assertIsNone(EnvCredentials().var_name("claude"))
        self.assertIsNone(EnvCredentials(anthropic_api_key="k").var_name("codex"))


if __name__ == "__main__":
    unittest.main()
