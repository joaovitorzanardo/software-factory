import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_store import TokenStore
from software_factory.providers.base import LimitReason
from software_factory.providers.config_store import ProviderStore
from software_factory.providers.limit_store import ProviderLimit, ProviderLimitStore

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


class ProviderLimitStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "token_usage.db")
        self.store = ProviderLimitStore(self.path)

    def test_no_limit_is_inactive(self) -> None:
        self.assertIsNone(self.store.active("claude", NOW))

    def test_limit_with_reset_expires_at_reset(self) -> None:
        limit = ProviderLimit("claude", LimitReason.FIVE_HOUR, int((NOW + timedelta(hours=1)).timestamp()), NOW)
        self.store.record(limit)
        self.assertEqual(self.store.active("claude", NOW), limit)
        self.assertIsNone(self.store.active("claude", NOW + timedelta(hours=1)))
        self.assertIsNone(self.store.active("codex", NOW))  # por provedor

    def test_limit_without_reset_stays_until_cleared(self) -> None:
        self.store.record(ProviderLimit("claude", LimitReason.API_CREDIT, None, NOW))
        self.assertIsNotNone(self.store.active("claude", NOW + timedelta(days=30)))
        self.assertTrue(self.store.clear("claude", started_before=NOW + timedelta(minutes=1)))
        self.assertIsNone(self.store.active("claude", NOW + timedelta(days=30)))
        self.assertFalse(self.store.clear("claude", started_before=NOW + timedelta(minutes=1)))

    def test_clear_keeps_limit_detected_after_session_start(self) -> None:  # Review Focus 3
        self.store.record(ProviderLimit("claude", LimitReason.API_CREDIT, None, NOW))
        self.assertFalse(self.store.clear("claude", started_before=NOW - timedelta(seconds=1)))
        self.assertIsNotNone(self.store.active("claude", NOW))

    def test_clear_compares_instants_not_offsets(self) -> None:
        self.store.record(ProviderLimit("claude", LimitReason.API_CREDIT, None, NOW))
        later_in_other_zone = (NOW + timedelta(minutes=1)).astimezone(
            datetime.now().astimezone().tzinfo
        )
        self.assertTrue(self.store.clear("claude", started_before=later_in_other_zone))

    def test_record_again_replaces(self) -> None:
        self.store.record(ProviderLimit("claude", LimitReason.API_CREDIT, None, NOW))
        weekly = ProviderLimit(
            "claude", LimitReason.SEVEN_DAY, int((NOW + timedelta(days=2)).timestamp()), NOW + timedelta(minutes=1)
        )
        self.store.record(weekly)
        self.assertEqual(self.store.active("claude", NOW + timedelta(minutes=2)), weekly)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM provider_limits").fetchone()[0], 1)

    def test_reopen_keeps_state_and_shares_file_with_token_store(self) -> None:
        TokenStore(self.path)
        ProviderStore(self.path, None)
        limit = ProviderLimit("codex", LimitReason.SEVEN_DAY, None, NOW)
        self.store.record(limit)
        self.assertEqual(ProviderLimitStore(self.path).active("codex", NOW), limit)


if __name__ == "__main__":
    unittest.main()
