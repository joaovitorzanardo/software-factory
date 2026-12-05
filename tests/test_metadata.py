import unittest
from typing import Any

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.metadata import (
    ISSUE_METADATA_QUERY,
    IssueSnapshot,
    ProjectSnapshot,
    fetch_issue_snapshot,
    parse_issue_snapshot,
    pull_number,
)

ISSUE: dict[str, Any] = {
    "id": "i1",
    "identifier": "ATL-12",
    "title": "Mapa",
    "url": "https://linear.app/x/issue/ATL-12",
    "priority": 2,
    "priorityLabel": "High",
    "labels": {"nodes": [{"name": "Feature"}]},
    "team": {"key": "ATL"},
    "parent": {"id": "e1", "identifier": "ATL-1", "title": "Épico"},
    "project": {
        "id": "p1",
        "name": "Atlas",
        "description": "Mapa",
        "url": "https://linear.app/x/project/atlas",
    },
}


class FakeLinear:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((query, variables))
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


class ParseIssueSnapshotTest(unittest.TestCase):
    def test_parse_full_issue(self):
        snap = parse_issue_snapshot(ISSUE, {"feature", "bug"})
        self.assertIsInstance(snap, IssueSnapshot)
        self.assertEqual(snap.issue_id, "i1")
        self.assertEqual(snap.identifier, "ATL-12")
        self.assertEqual(
            snap.project,
            ProjectSnapshot("p1", "Atlas", "ATL", "Mapa", "https://linear.app/x/project/atlas"),
        )
        self.assertEqual((snap.epic_id, snap.epic_identifier, snap.epic_title), ("e1", "ATL-1", "Épico"))
        self.assertEqual((snap.type, snap.priority, snap.priority_label), ("Feature", 2, "High"))

    def test_parse_issue_without_project_or_parent(self):
        snap = parse_issue_snapshot(
            {**ISSUE, "project": None, "parent": None, "labels": {"nodes": []}}, {"feature"}
        )
        self.assertIsNone(snap.project)
        self.assertIsNone(snap.epic_id)
        self.assertIsNone(snap.type)

    def test_type_matches_case_insensitively(self):
        issue = {**ISSUE, "labels": {"nodes": [{"name": "Improvement"}, {"name": "BUG"}]}}
        self.assertEqual(parse_issue_snapshot(issue, {"feature", "bug"}).type, "BUG")


class FetchIssueSnapshotTest(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_returns_snapshot(self):
        linear = FakeLinear({"issue": ISSUE})
        snap = await fetch_issue_snapshot(linear, "i1", ["feature"])  # type: ignore[arg-type]
        self.assertEqual(snap.identifier, "ATL-12")
        self.assertEqual(linear.calls, [(ISSUE_METADATA_QUERY, {"id": "i1"})])

    async def test_fetch_returns_none_for_missing_issue(self):
        linear = FakeLinear({"issue": None})
        self.assertIsNone(await fetch_issue_snapshot(linear, "x", ["feature"]))  # type: ignore[arg-type]

    async def test_fetch_returns_none_when_linear_says_entity_not_found(self):
        error = ApplicationError("Linear respondeu com erro: Entity not found: Issue", non_retryable=True)
        linear = FakeLinear(error)  # type: ignore[arg-type]
        self.assertIsNone(await fetch_issue_snapshot(linear, "x", ["feature"]))  # type: ignore[arg-type]

    async def test_fetch_reraises_other_application_errors(self):
        linear = FakeLinear(ApplicationError("Linear respondeu com erro: boom"))  # type: ignore[arg-type]
        with self.assertRaises(ApplicationError):
            await fetch_issue_snapshot(linear, "x", ["feature"])  # type: ignore[arg-type]


class PullNumberTest(unittest.TestCase):
    def test_pull_number(self):
        self.assertEqual(pull_number("https://github.com/acme/app/pull/142"), 142)
        self.assertIsNone(pull_number("https://github.com/acme/app"))
