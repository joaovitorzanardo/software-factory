import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet

from software_factory.orchestration.token_store import SCHEMA_VERSION, TokenStore
from software_factory.providers.config_store import (
    DEFAULT_PROVIDER_CONFIG,
    MasterKeyMissing,
    ProviderConfig,
    ProviderStore,
)
from software_factory.providers.credentials import CredentialKind
from software_factory.providers.secrets import SecretBox, SecretDecryptError
from software_factory.storage import connect

KEY = Fernet.generate_key().decode()


class ProviderStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "t.db")
        self.store = ProviderStore(self.path, SecretBox(KEY))

    def test_migration_race_duplicate_column_is_ignored(self):
        # Outro processo migrou entre o PRAGMA e o ALTER: simula o PRAGMA sem a coluna.
        class Racy:
            def __init__(self, conn):
                self._conn = conn

            def execute(self, sql, *args):
                if sql.startswith("PRAGMA table_info(provider_credentials)"):
                    return iter([])
                return self._conn.execute(sql, *args)

            def __getattr__(self, name):
                return getattr(self._conn, name)

            def __enter__(self):
                self._conn.__enter__()
                return self

            def __exit__(self, *exc):
                return self._conn.__exit__(*exc)

        with mock.patch(
            "software_factory.providers.config_store.connect", lambda path: Racy(connect(path))
        ):
            ProviderStore(self.path, SecretBox(KEY))

    def test_default_config_without_row(self):
        self.assertEqual(self.store.get_config(), DEFAULT_PROVIDER_CONFIG)

    def test_save_and_read_config(self):
        self.store.save_config(ProviderConfig("codex", "claude", True))
        self.assertEqual(ProviderStore(self.path, None).get_config(), ProviderConfig("codex", "claude", True))

    def test_save_config_overwrites(self):
        self.store.save_config(ProviderConfig("codex", "claude", True))
        self.store.save_config(ProviderConfig("claude"))
        self.assertEqual(self.store.get_config(), ProviderConfig("claude"))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM provider_config").fetchone()[0], 1)

    def test_invalid_configs(self):
        for args in [("gemini",), ("claude", "claude"), ("claude", None, True), ("claude", "x")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                ProviderConfig(*args)

    def test_credential_round_trip(self):
        self.store.set_credential("claude", CredentialKind.ACCOUNT, "sk-ant-oat-segredo")
        cred = self.store.get_credential("claude")
        self.assertEqual((cred.kind, cred.value), (CredentialKind.ACCOUNT, "sk-ant-oat-segredo"))

    def test_set_credential_replaces_kind(self):
        self.store.set_credential("claude", CredentialKind.ACCOUNT, "a")
        self.store.set_credential("claude", CredentialKind.API_KEY, "b")
        cred = self.store.get_credential("claude")
        self.assertEqual((cred.kind, cred.value), (CredentialKind.API_KEY, "b"))
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM provider_credentials").fetchone()[0], 1)

    def test_value_never_plaintext_on_disk(self):
        # uma conexão aberta impede o checkpoint: a linha fica no -wal
        with closing(connect(self.path)) as keep:
            keep.execute("SELECT 1").fetchone()
            self.store.set_credential("codex", CredentialKind.API_KEY, "sk-proj-segredo-123")
            files = list(Path(self.path).parent.glob(Path(self.path).name + "*"))
            wal = Path(self.path + "-wal")
            self.assertTrue(wal.exists() and wal.stat().st_size > 0)
            for file in files:
                self.assertNotIn(b"sk-proj-segredo-123", file.read_bytes())

    def test_repr_hides_value(self):
        self.store.set_credential("claude", CredentialKind.API_KEY, "sk-ant-x")
        self.assertNotIn("sk-ant-x", repr(self.store.get_credential("claude")))

    def test_missing_key_on_read(self):
        self.store.set_credential("claude", CredentialKind.API_KEY, "k")
        reader = ProviderStore(self.path, None)
        self.assertTrue(reader.has_credential("claude"))
        with self.assertRaises(MasterKeyMissing):
            reader.get_credential("claude")

    def test_credential_kind_without_key(self):
        self.store.set_credential("claude", CredentialKind.ACCOUNT, "k")
        reader = ProviderStore(self.path, None)
        self.assertEqual(reader.credential_kind("claude"), CredentialKind.ACCOUNT)
        self.assertIsNone(reader.credential_kind("codex"))

    def test_missing_key_on_write(self):
        with self.assertRaises(MasterKeyMissing):
            ProviderStore(self.path, None).set_credential("claude", CredentialKind.API_KEY, "k")

    def test_wrong_key(self):
        self.store.set_credential("claude", CredentialKind.API_KEY, "k")
        other = ProviderStore(self.path, SecretBox(Fernet.generate_key().decode()))
        with self.assertRaises(SecretDecryptError):
            other.get_credential("claude")

    def test_rejects_empty_value_and_unknown_provider(self):
        for provider, value in [("claude", ""), ("gemini", "k")]:
            with self.subTest(provider=provider), self.assertRaises(ValueError):
                self.store.set_credential(provider, CredentialKind.API_KEY, value)

    def test_delete_credential(self):
        self.store.set_credential("claude", CredentialKind.API_KEY, "k")
        self.assertTrue(self.store.delete_credential("claude"))
        self.assertFalse(self.store.delete_credential("claude"))
        self.assertIsNone(self.store.get_credential("claude"))

    def test_store_shares_file_with_token_store(self):
        TokenStore(self.path)
        ProviderStore(self.path, SecretBox(KEY))
        TokenStore(self.path)
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)

    def test_expires_at_round_trip(self):
        when = datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)
        self.store.set_credential("claude", CredentialKind.ACCOUNT, "k", expires_at=when)
        self.assertEqual(self.store.get_credential("claude").expires_at, when)

    def test_paste_clears_expires_at(self):
        when = datetime.now(UTC) + timedelta(days=1)
        self.store.set_credential("claude", CredentialKind.ACCOUNT, "k", expires_at=when)
        self.store.set_credential("claude", CredentialKind.ACCOUNT, "k2")
        self.assertIsNone(self.store.get_credential("claude").expires_at)

    def test_old_db_gets_expires_at_column(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("DROP TABLE provider_credentials")
            conn.execute(
                "CREATE TABLE provider_credentials(provider TEXT PRIMARY KEY, kind TEXT NOT NULL, "
                "ciphertext TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT INTO provider_credentials VALUES (?, ?, ?, ?)",
                ("claude", "api_key", SecretBox(KEY).encrypt("antigo"), "2026-01-01T00:00:00+00:00"),
            )
        store = ProviderStore(self.path, SecretBox(KEY))
        stored = store.get_credential("claude")
        self.assertEqual(stored.value, "antigo")
        self.assertIsNone(stored.expires_at)

    def test_can_write(self):
        self.assertFalse(ProviderStore(self.path, None).can_write())
        self.assertTrue(self.store.can_write())


if __name__ == "__main__":
    unittest.main()
