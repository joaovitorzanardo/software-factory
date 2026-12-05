import tempfile
import unittest
from pathlib import Path
from typing import Any

from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from software_factory.orchestration.metadata_activities import MetadataActivities
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.models import (
    PR_OPEN,
    IssueRecordRequest,
    PullRecord,
    RepoTarget,
)
from tests.test_metadata import ISSUE

TARGET = RepoTarget("acme/app", "pytest", default_branch="main")


class FakeLinear:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    async def execute(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        return self.data


class MetadataActivitiesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = MetadataStore(str(Path(self._tmp.name) / "m.db"))

    def activities(self, data: dict[str, Any]) -> MetadataActivities:
        return MetadataActivities(FakeLinear(data), self.store, ["feature", "bug"])  # type: ignore[arg-type]

    async def test_record_issue_upserts_project_and_issue(self) -> None:
        acts = self.activities({"issue": ISSUE})
        request = IssueRecordRequest("i1", TARGET, (), True)
        await ActivityEnvironment().run(acts.record_issue, request)
        issue = self.store.get_issue("i1")
        project = self.store.get_project("p1")
        self.assertEqual(issue["identifier"], "ATL-12")
        self.assertEqual(issue["repo"], "acme/app")
        self.assertIsNotNone(issue["started_at"])
        self.assertEqual(project["name"], "Atlas")
        self.assertEqual(project["repo"], "acme/app")

    async def test_record_issue_without_project_writes_only_issue(self) -> None:
        acts = self.activities({"issue": {**ISSUE, "project": None}})
        await ActivityEnvironment().run(acts.record_issue, IssueRecordRequest("i1"))
        self.assertIsNone(self.store.get_issue("i1")["project_id"])
        self.assertIsNone(self.store.get_project("p1"))

    async def test_record_issue_missing_in_linear_is_non_retryable(self) -> None:
        acts = self.activities({"issue": None})
        with self.assertRaises(ApplicationError) as ctx:
            await ActivityEnvironment().run(acts.record_issue, IssueRecordRequest("i1"))
        self.assertTrue(ctx.exception.non_retryable)

    async def test_record_pull_without_issue_does_not_raise(self) -> None:
        acts = self.activities({"issue": ISSUE})
        await ActivityEnvironment().run(acts.record_pull, PullRecord("nope", "u", PR_OPEN))

    async def test_record_pull_writes_pull(self) -> None:
        acts = self.activities({"issue": ISSUE})
        await ActivityEnvironment().run(acts.record_issue, IssueRecordRequest("i1"))
        url = "https://github.com/acme/app/pull/7"
        await ActivityEnvironment().run(acts.record_pull, PullRecord("i1", url, PR_OPEN))
        self.assertEqual(self.store.get_issue("i1")["pr_number"], 7)


if __name__ == "__main__":
    unittest.main()
