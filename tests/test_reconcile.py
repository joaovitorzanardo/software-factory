import unittest
from typing import Any

from software_factory.orchestration.reconcile import pending_issue
from tests.payloads import BUG, DOCS, FEATURE

TRIGGERS = ("Feature", "Bug")
CREATED = "2026-11-14T09:00:00.000Z"


def node(
    state: str,
    labels: list[dict[str, str]],
    created_at: str = CREATED,
    history: list[dict[str, Any]] | None = None,
    relations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": "issue-1",
        "identifier": "ENG-12",
        "title": "Login",
        "description": "Descrição",
        "url": "https://linear.app/acme/issue/ENG-12",
        "createdAt": created_at,
        "state": {"name": state},
        "labels": {"nodes": labels},
        "history": {"nodes": history or []},
        "inverseRelations": {"nodes": relations or []},
    }


def entry(created_at: str, to_state: str | None = None, added: list[str] | None = None):
    return {
        "createdAt": created_at,
        "toState": {"name": to_state} if to_state else None,
        "addedLabelIds": added,
    }


BLOCKER_DONE = "2026-11-20T10:00:00.000Z"
RELATIONS = [
    {
        "type": "blocks",
        "issue": {
            "identifier": "ENG-1",
            "completedAt": BLOCKER_DONE,
            "state": {"type": "completed"},
        },
    }
]


class TestPendingIssue(unittest.TestCase):
    def test_plan_trigger_includes_blocker_completion(self) -> None:
        pending = pending_issue(node("To Do", [FEATURE], relations=RELATIONS), TRIGGERS)
        self.assertEqual(pending.triggered_at, BLOCKER_DONE)

    def test_implement_trigger_ignores_blocker_completion(self) -> None:
        pending = pending_issue(node("In Progress", [FEATURE], relations=RELATIONS), TRIGGERS)
        self.assertEqual(pending.triggered_at, CREATED)

    def test_node_without_relations_keeps_old_trigger(self) -> None:
        n = node("To Do", [FEATURE])
        del n["inverseRelations"]
        self.assertEqual(pending_issue(n, TRIGGERS).triggered_at, CREATED)

    def test_todo_with_label_is_plan(self) -> None:
        pending = pending_issue(node("To Do", [FEATURE]), TRIGGERS)
        self.assertEqual(pending.kind, "plan")
        self.assertEqual(pending.issue.issue_id, "issue-1")
        self.assertEqual(pending.issue.identifier, "ENG-12")
        self.assertEqual(pending.issue.url, "https://linear.app/acme/issue/ENG-12")
        self.assertEqual(pending.triggered_at, CREATED)

    def test_label_case_insensitive(self) -> None:
        self.assertIsNotNone(pending_issue(node("to do", [BUG]), TRIGGERS))

    def test_no_trigger_label_is_none(self) -> None:
        self.assertIsNone(pending_issue(node("To Do", [DOCS]), TRIGGERS))

    def test_in_planning_is_none(self) -> None:
        self.assertIsNone(pending_issue(node("In Planning", [FEATURE]), TRIGGERS))

    def test_plan_trigger_is_latest_label_add(self) -> None:
        history = [
            entry("2026-11-15T10:00:00.000Z", added=["label-feature"]),
            entry("2026-11-15T12:00:00.000Z", added=["label-docs"]),
        ]
        pending = pending_issue(node("To Do", [FEATURE, DOCS], history=history), TRIGGERS)
        self.assertEqual(pending.triggered_at, "2026-11-15T10:00:00.000Z")

    def test_in_progress_trigger_is_latest_entry_into_state(self) -> None:
        history = [
            entry("2026-11-15T10:00:00.000Z", to_state="In Progress"),
            entry("2026-11-15T12:00:00.000Z", to_state="In Progress"),
            entry("2026-11-15T11:00:00.000Z", to_state="In Review"),
        ]
        pending = pending_issue(node("In Progress", [FEATURE], history=history), TRIGGERS)
        self.assertEqual(pending.kind, "implement")
        self.assertEqual(pending.triggered_at, "2026-11-15T12:00:00.000Z")

    def test_in_review_without_history_uses_created_at(self) -> None:
        pending = pending_issue(node("In Review", [FEATURE]), TRIGGERS)
        self.assertEqual(pending.kind, "review")
        self.assertEqual(pending.triggered_at, CREATED)

    def test_plan_trigger_includes_entry_into_todo(self) -> None:
        history = [
            entry("2026-11-15T10:00:00.000Z", added=["label-feature"]),
            entry("2026-11-16T09:00:00.000Z", to_state="To Do"),
            entry("2026-11-16T08:00:00.000Z", to_state="Backlog"),
        ]
        pending = pending_issue(node("To Do", [FEATURE], history=history), TRIGGERS)
        self.assertEqual(pending.kind, "plan")
        self.assertEqual(pending.triggered_at, "2026-11-16T09:00:00.000Z")
