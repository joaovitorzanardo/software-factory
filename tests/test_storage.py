import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from software_factory.orchestration.token_store import TokenStore
from software_factory.storage import BUSY_TIMEOUT_S, connect


class ConnectTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self._tmp.name) / "test.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_connect_uses_wal(self):
        with closing(connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_connect_sets_busy_timeout(self):
        with closing(connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], BUSY_TIMEOUT_S * 1000)

    def test_token_store_file_is_wal(self):
        TokenStore(self.path)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")


if __name__ == "__main__":
    unittest.main()
