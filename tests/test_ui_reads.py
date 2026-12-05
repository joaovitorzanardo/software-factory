import os
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime

from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.token_usage import TokenCounts, WindowSample
from software_factory.ui.reads import latest_window, readonly, tokens_json, workspace_counts
from tests.ui_fixtures import record_sessions, session_record


def epoch(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


class ReadTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.db = os.path.join(tmp.name, "token_usage.db")


class WindowTest(ReadTestCase):
    def test_banco_ausente(self) -> None:
        with readonly(self.db) as conn:
            self.assertIsNone(conn)
        self.assertFalse(os.path.exists(self.db))

    def seed_windows(self) -> None:
        record_sessions(
            self.db,
            session_record("s1", windows=(WindowSample(1000, 0.1, 0.4),)),
            session_record("s2", windows=(WindowSample(2000, 0.5, 0.85),)),
        )

    def test_janela_atual(self) -> None:
        self.seed_windows()
        with readonly(self.db) as conn:
            sample = latest_window(conn, "claude", epoch(1500))
        self.assertEqual((sample.resets_at, sample.last), (2000, 0.85))

    def test_janela_virada(self) -> None:
        self.seed_windows()
        with readonly(self.db) as conn:
            self.assertIsNone(latest_window(conn, "claude", epoch(2000)))

    def test_janela_sem_banco(self) -> None:
        with readonly(self.db) as conn:
            self.assertIsNone(latest_window(conn, "claude", epoch(0)))

    def test_workspace_counts(self) -> None:
        record_sessions(self.db, session_record("s1"), session_record("s2"))
        with readonly(self.db) as conn:
            self.assertEqual(workspace_counts(conn), (0, 2))

    def test_workspace_counts_com_projetos(self) -> None:
        MetadataStore(self.db)
        with readonly(self.db) as conn:
            self.assertEqual(workspace_counts(conn), (0, 0))
        with readonly(self.db) as conn:
            self.assertEqual(workspace_counts(None), (0, 0))


class TokensJsonTest(unittest.TestCase):
    def test_formato(self) -> None:
        self.assertEqual(
            tokens_json(TokenCounts(1, 2, 3, 4), 0.5),
            {"input": 1, "output": 2, "cache_write": 3, "cache_read": 4, "total": 10, "cost_usd": 0.5},
        )
        self.assertIsNone(tokens_json(TokenCounts(), None)["cost_usd"])


if __name__ == "__main__":
    unittest.main()
