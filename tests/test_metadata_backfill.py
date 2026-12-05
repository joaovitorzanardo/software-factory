import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

from temporalio.exceptions import ApplicationError

from software_factory.orchestration import metadata_backfill
from software_factory.orchestration.metadata_backfill import BackfillReport, backfill, main
from software_factory.orchestration.metadata_store import MetadataStore
from tests.test_metadata import ISSUE

LABELS = ["feature", "bug"]


class FakeLinear:
    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.asked: list[str] = []

    async def execute(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        issue_id = variables["id"]
        self.asked.append(issue_id)
        response = self.responses[issue_id]
        if isinstance(response, Exception):
            raise response
        return response


def issue(issue_id: str) -> dict[str, Any]:
    return {"issue": {**ISSUE, "id": issue_id, "identifier": f"ATL-{issue_id}"}}


class BackfillTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = str(Path(self._tmp.name) / "m.db")
        self.store = MetadataStore(self.path)

    def _sessions(self, *issue_ids: str) -> None:
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS sessions(issue_id TEXT)")
            conn.executemany("INSERT INTO sessions(issue_id) VALUES (?)", [(i,) for i in issue_ids])

    async def test_backfill_records_unknown_issues(self) -> None:
        self._sessions("i1", "i2")
        linear = FakeLinear({"i1": issue("i1"), "i2": issue("i2")})
        report = await backfill(self.store, linear, LABELS)  # type: ignore[arg-type]
        self.assertEqual(report.recorded, 2)
        row = self.store.get_issue("i1")
        self.assertEqual(row["identifier"], "ATL-i1")
        self.assertIsNone(row["started_at"])
        self.assertIsNotNone(self.store.get_project("p1"))

    async def test_backfill_continues_after_missing_and_failed(self) -> None:
        self._sessions("i1", "i2", "i3")
        linear = FakeLinear(
            {"i1": {"issue": None}, "i2": ApplicationError("boom"), "i3": issue("i3")}
        )
        report = await backfill(self.store, linear, LABELS)  # type: ignore[arg-type]
        self.assertEqual(report.recorded, 1)
        self.assertEqual(report.missing, ["i1"])
        self.assertEqual(report.failed, ["i2"])

    async def test_backfill_counts_entity_not_found_as_missing(self) -> None:
        self._sessions("i1")
        error = ApplicationError("Linear respondeu com erro: Entity not found: Issue", non_retryable=True)
        report = await backfill(self.store, FakeLinear({"i1": error}), LABELS)  # type: ignore[arg-type]
        self.assertEqual(report.missing, ["i1"])
        self.assertEqual(report.failed, [])

    async def test_backfill_skips_known_issues(self) -> None:
        self._sessions("i1")
        linear = FakeLinear({"i1": issue("i1")})
        await backfill(self.store, linear, LABELS)  # type: ignore[arg-type]
        linear.asked.clear()
        report = await backfill(self.store, linear, LABELS)  # type: ignore[arg-type]
        self.assertEqual(linear.asked, [])
        self.assertEqual(report.recorded, 0)


class MainTest(unittest.TestCase):
    def _run(self, report: BackfillReport) -> int:
        async def fake(*args: Any, **kwargs: Any) -> BackfillReport:
            return report

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            "os.environ", {"LINEAR_API_KEY": "k", "TOKEN_USAGE_DB": str(Path(tmp) / "m.db")}
        ), mock.patch.object(metadata_backfill, "load_dotenv"), mock.patch.object(
            metadata_backfill, "backfill", fake
        ):
            return main([])

    def test_main_exit_code(self) -> None:
        self.assertEqual(self._run(BackfillReport(recorded=1, failed=["i2"])), 1)
        self.assertEqual(self._run(BackfillReport(recorded=1, missing=["i1"])), 0)

    def test_main_requires_linear_key(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True), mock.patch.object(
            metadata_backfill, "load_dotenv"
        ):
            self.assertEqual(main([]), 1)


if __name__ == "__main__":
    unittest.main()
