import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta

from software_factory.providers.test_store import ConnectionTest, ProviderTestStore

T1 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
T2 = T1 + timedelta(minutes=5)


class ProviderTestStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ProviderTestStore(os.path.join(self.tmp.name, "token_usage.db"))

    def test_last_returns_latest_record(self) -> None:
        self.store.record(ConnectionTest("claude", T1, False, True, "HTTP 401", None, None, "fp1"))
        self.store.record(ConnectionTest("claude", T2, True, False, None, "a@b.c", "max", "fp2"))
        last = self.store.last("claude")
        assert last is not None
        self.assertEqual(last.fingerprint, "fp2")
        self.assertTrue(last.ok)
        self.assertFalse(last.auth_error)
        self.assertEqual((last.account, last.plan, last.message), ("a@b.c", "max", None))
        self.assertIsNone(self.store.last("codex"))

    def test_tested_at_roundtrips_with_timezone(self) -> None:
        self.store.record(ConnectionTest("codex", T1, True, False, None, None, None, "fp"))
        last = self.store.last("codex")
        assert last is not None
        self.assertEqual(last.tested_at, T1)
        self.assertEqual(last.tested_at.utcoffset(), timedelta(0))


if __name__ == "__main__":
    unittest.main()
