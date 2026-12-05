import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from software_factory.orchestration.event_store import EventStore
from software_factory.orchestration.metadata import IssueSnapshot, ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.models import (
    MERGE_METHOD_SQUASH,
    PR_CLOSED,
    PR_MERGED,
    PR_OPEN,
    ExecutionEvent,
    PullRecord,
    RepoTarget,
)
from software_factory.orchestration.token_store import TokenStore

T1 = "2026-12-05T10:00:00+00:00"
T2 = "2026-12-05T11:00:00+00:00"
T3 = "2026-12-05T12:00:00+00:00"

PROJECT = ProjectSnapshot("p1", "Atlas", "ATL", "Descrição", "https://linear.app/p1")


def snapshot(**overrides) -> IssueSnapshot:
    fields = dict(
        issue_id="i1", identifier="ATL-12", title="Título", url="https://linear.app/i1",
        project=PROJECT, epic_id="e1", epic_identifier="ATL-1", epic_title="Épico",
        type="Feature", priority=2, priority_label="High",
    )
    fields.update(overrides)
    return IssueSnapshot(**fields)


TARGET = RepoTarget("acme/app", "pytest", default_branch="main")


class MetadataStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = str(Path(self._tmp.name) / "meta.db")
        self.store = MetadataStore(self.path)

    def _seed(self, **issue_overrides) -> None:
        self.store.upsert_project(PROJECT, TARGET, ["feature", "bug"], T1)
        self.store.upsert_issue(snapshot(**issue_overrides), TARGET, None, True, T1)

    def test_upsert_project_and_issue(self) -> None:
        self._seed()
        project = self.store.get_project("p1")
        self.assertEqual(project["repo"], "acme/app")
        self.assertEqual(project["default_branch"], "main")
        self.assertEqual(project["test_command"], "pytest")
        self.assertEqual(project["trigger_labels"], ["bug", "feature"])
        self.assertEqual(project["prefix"], "ATL")
        issue = self.store.get_issue("i1")
        self.assertEqual(issue["branch"], "factory/ATL-12")
        self.assertEqual(issue["repo"], "acme/app")
        self.assertEqual(issue["started_at"], T1)
        self.assertEqual(issue["type"], "Feature")
        self.assertEqual(issue["epic_identifier"], "ATL-1")
        self.assertEqual(issue["project_id"], "p1")

    def test_unknown_getters_return_none(self) -> None:
        self.assertIsNone(self.store.get_issue("x"))
        self.assertIsNone(self.store.get_project("x"))

    def test_started_at_is_kept(self) -> None:
        self._seed()
        self.store.upsert_issue(snapshot(title="Novo"), TARGET, None, True, T2)
        issue = self.store.get_issue("i1")
        self.assertEqual(issue["started_at"], T1)
        self.assertEqual(issue["updated_at"], T2)
        self.assertEqual(issue["title"], "Novo")

    def test_started_false_leaves_started_at_null(self) -> None:
        self.store.upsert_issue(snapshot(), None, None, False, T1)
        self.assertIsNone(self.store.get_issue("i1")["started_at"])

    def test_upsert_without_target_keeps_repo(self) -> None:
        self._seed()
        before_issue = self.store.get_issue("i1")
        before_project = self.store.get_project("p1")
        self.store.upsert_project(PROJECT, None, ["feature", "bug"], T2)
        self.store.upsert_issue(snapshot(), None, None, False, T2)
        issue = self.store.get_issue("i1")
        project = self.store.get_project("p1")
        for key in ("repo", "branch"):
            self.assertEqual(issue[key], before_issue[key])
        for key in ("repo", "default_branch", "test_command"):
            self.assertEqual(project[key], before_project[key])

    def test_empty_default_branch_does_not_erase(self) -> None:
        self._seed()
        self.store.upsert_project(
            PROJECT, RepoTarget("acme/app", "pytest", default_branch=""), ["feature"], T2
        )
        self.assertEqual(self.store.get_project("p1")["default_branch"], "main")

    def test_blocked_by_set_kept_and_cleared(self) -> None:
        self.store.upsert_issue(snapshot(), None, ("ATL-3", "ATL-4"), False, T1)
        self.assertEqual(self.store.get_issue("i1")["blocked_by"], ["ATL-3", "ATL-4"])
        self.store.upsert_issue(snapshot(), None, None, False, T2)
        self.assertEqual(self.store.get_issue("i1")["blocked_by"], ["ATL-3", "ATL-4"])
        self.store.upsert_issue(snapshot(), None, (), False, T3)
        self.assertEqual(self.store.get_issue("i1")["blocked_by"], [])

    def test_issue_without_project(self) -> None:
        self.store.upsert_issue(snapshot(project=None), TARGET, None, True, T1)
        self.assertIsNone(self.store.get_issue("i1")["project_id"])

    def test_record_pull_open_then_merged(self) -> None:
        self._seed()
        url = "https://github.com/acme/app/pull/142"
        self.assertTrue(self.store.record_pull(PullRecord("i1", url, PR_OPEN), T2))
        issue = self.store.get_issue("i1")
        self.assertEqual(issue["pr_number"], 142)
        self.assertEqual(issue["pr_state"], "open")
        self.assertIsNone(issue["finished_at"])
        record = PullRecord("i1", url, PR_MERGED, "abc", MERGE_METHOD_SQUASH)
        self.assertTrue(self.store.record_pull(record, T3))
        issue = self.store.get_issue("i1")
        self.assertEqual(issue["pr_merge_sha"], "abc")
        self.assertEqual(issue["pr_merge_method"], "squash")
        self.assertEqual(issue["finished_at"], T3)

    def test_merged_state_is_final(self) -> None:
        self._seed()
        url = "https://github.com/acme/app/pull/142"
        self.store.record_pull(PullRecord("i1", url, PR_MERGED, "abc", MERGE_METHOD_SQUASH), T2)
        self.store.record_pull(PullRecord("i1", url, PR_CLOSED), T3)
        self.store.record_pull(PullRecord("i1", url, PR_OPEN), T3)
        issue = self.store.get_issue("i1")
        self.assertEqual(issue["pr_state"], "merged")
        self.assertEqual(issue["finished_at"], T2)

    def test_record_pull_without_issue_returns_false(self) -> None:
        url = "https://github.com/acme/app/pull/1"
        self.assertFalse(self.store.record_pull(PullRecord("nope", url, PR_OPEN), T1))

    def test_unknown_issue_ids(self) -> None:
        self.assertEqual(self.store.unknown_issue_ids(), [])
        TokenStore(self.path)
        events = EventStore(self.path)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            for key, issue_id in (("s1", "i1"), ("s2", "i2")):
                conn.execute("INSERT INTO sessions(key, issue_id, stage) VALUES (?,?,?)",
                             (key, issue_id, "plan"))
        events.record(ExecutionEvent(
            key="k1", issue_id="i3", workflow_id="w", run_id="r", level="INFO",
            kind="question", text="t", created_at=T1,
        ))
        events.record(ExecutionEvent(
            key="k2", issue_id="i2", workflow_id="w", run_id="r", level="INFO",
            kind="question", text="t", created_at=T1,
        ))
        self.store.upsert_issue(snapshot(issue_id="i1"), None, None, False, T1)
        self.assertEqual(self.store.unknown_issue_ids(), ["i2", "i3"])


if __name__ == "__main__":
    unittest.main()
