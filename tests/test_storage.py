import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from software_factory.orchestration.token_store import TokenStore
from software_factory.storage import BUSY_TIMEOUT_S, DatabaseMissing, connect, connect_readonly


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

    def test_readonly_reads_while_writer_holds_transaction(self):
        with closing(connect(self.path)) as w, w:
            w.execute("CREATE TABLE t(x)")
            w.execute("INSERT INTO t VALUES (1)")
        writer = connect(self.path)
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("INSERT INTO t VALUES (2)")
        try:
            with closing(connect_readonly(self.path)) as r:
                self.assertEqual(r.execute("SELECT x FROM t").fetchall(), [(1,)])
        finally:
            writer.rollback()
            writer.close()

    def test_readonly_rejects_writes(self):
        with closing(connect(self.path)) as w, w:
            w.execute("CREATE TABLE t(x)")
        with closing(connect_readonly(self.path)) as r:
            with self.assertRaises(sqlite3.OperationalError):
                r.execute("INSERT INTO t VALUES (1)")

    def test_readonly_missing_db_raises_and_creates_nothing(self):
        with self.assertRaises(DatabaseMissing):
            connect_readonly(self.path)
        self.assertFalse(Path(self.path).exists())

    def test_readonly_path_with_special_characters(self):
        path = str(Path(self._tmp.name) / "a b?c#d.db")
        with closing(connect(path)) as w, w:
            w.execute("CREATE TABLE t(x)")
        with closing(connect_readonly(path)) as r:
            self.assertEqual(r.execute("SELECT count(*) FROM t").fetchone(), (0,))
        self.assertEqual(
            sorted(p.name for p in Path(self._tmp.name).iterdir() if p.suffix == ".db"), ["a b?c#d.db"]
        )

    def test_token_store_file_is_wal(self):
        TokenStore(self.path)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")


if __name__ == "__main__":
    unittest.main()
