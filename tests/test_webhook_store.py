import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from software_factory.orchestration.token_store import TokenStore
from software_factory.orchestration.webhook_store import WebhookStore


class WebhookStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self._tmp.name) / "t.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_touch_then_last_received(self):
        store = WebhookStore(self.path)
        store.touch(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
        store.touch(datetime(2026, 12, 5, 13, 0, tzinfo=UTC))
        self.assertEqual(store.last_received(), datetime(2026, 12, 5, 13, 0, tzinfo=UTC))

    def test_last_received_without_db_is_none_and_creates_nothing(self):
        self.assertIsNone(WebhookStore(self.path).last_received())
        self.assertFalse(Path(self.path).exists())

    def test_last_received_db_without_table_is_none(self):
        TokenStore(self.path)
        self.assertIsNone(WebhookStore(self.path).last_received())

    def test_does_not_touch_user_version(self):
        TokenStore(self.path)
        with closing(sqlite3.connect(self.path)) as c:
            before = c.execute("PRAGMA user_version").fetchone()
        WebhookStore(self.path).touch(datetime.now(UTC))
        with closing(sqlite3.connect(self.path)) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone(), before)


if __name__ == "__main__":
    unittest.main()
