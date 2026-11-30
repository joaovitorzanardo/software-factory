import unittest
import uuid

from software_factory.orchestration.dependencies import blocked_comment_id
from software_factory.orchestration.models import Blocker
from software_factory.orchestration.repo_queue import (
    issue_state,
    next_queued,
    queued_comment_id,
    render_queued_comment,
    repo_holders,
)

LABELS = ("feature",)


def node(
    id,
    state,
    labels=("Feature",),
    repo="acme/app",
    pin=None,
    created="2026-11-30T10:00:00.000Z",
    blockers=(),
    project=True,
):
    return {
        "id": id,
        "identifier": id.upper(),
        "title": f"Title {id}",
        "description": None,
        "url": f"https://l/{id}",
        "createdAt": created,
        "state": {"name": state},
        "labels": {"nodes": [{"id": f"l-{n}", "name": n} for n in labels]},
        "history": {"nodes": []},
        "inverseRelations": {
            "nodes": [
                {
                    "type": "blocks",
                    "issue": {
                        "identifier": b,
                        "title": "t",
                        "url": None,
                        "completedAt": None,
                        "state": {"name": "In Progress", "type": "started"},
                    },
                }
                for b in blockers
            ]
        },
        "attachments": {
            "nodes": [{"url": f"https://github.com/{pin}/tree/factory/{id.upper()}"}] if pin else []
        },
        "project": {
            "name": "P",
            "externalLinks": {"nodes": [{"url": f"https://github.com/{repo}"}]},
        }
        if project
        else None,
    }


class TestRepoHolders(unittest.TestCase):
    def test_holders_in_holding_states_same_repo(self):
        nodes = [
            node("a", "In Progress"),
            node("b", "In Review", repo="acme/other"),
            node("c", "To Do"),
            node("d", "in planning", repo="ACME/App"),
        ]
        holders = repo_holders(nodes, "acme/app", LABELS, exclude_issue_id="x")
        self.assertEqual([h.identifier for h in holders], ["A", "D"])
        self.assertEqual(holders[0], Blocker("A", "Title a", "In Progress", "https://l/a"))

    def test_holders_require_trigger_label(self):
        nodes = [node("a", "In Progress", labels=("Chore",))]
        self.assertEqual(repo_holders(nodes, "acme/app", LABELS, exclude_issue_id="x"), [])

    def test_holders_exclude_the_issue_itself(self):
        nodes = [node("a", "In Progress")]
        self.assertEqual(repo_holders(nodes, "acme/app", LABELS, exclude_issue_id="a"), [])

    def test_pin_overrides_project_repo(self):
        nodes = [node("a", "In Progress", pin="acme/other")]
        self.assertEqual(repo_holders(nodes, "acme/app", LABELS, exclude_issue_id="x"), [])
        self.assertEqual(
            len(repo_holders(nodes, "acme/other", LABELS, exclude_issue_id="x")), 1
        )

    def test_unresolvable_issue_is_ignored(self):
        nodes = [node("a", "In Progress", project=False), node("b", "To Do", project=False)]
        self.assertEqual(repo_holders(nodes, "acme/app", LABELS, exclude_issue_id="x"), [])
        self.assertEqual(next_queued(nodes, LABELS, repo=None), [])


class TestIssueState(unittest.TestCase):
    def test_state_of_the_issue(self):
        nodes = [node("a", "To Do"), node("b", "In Progress")]
        self.assertEqual(issue_state(nodes, "b"), "In Progress")

    def test_missing_issue_is_none(self):
        self.assertIsNone(issue_state([node("a", "To Do")], "z"))


class TestNextQueued(unittest.TestCase):
    def test_picks_oldest_per_free_repo(self):
        nodes = [
            node("a", "To Do", created="2026-11-30T12:00:00.000Z"),
            node("b", "To Do", created="2026-11-30T11:00:00.000Z"),
            node("c", "To Do", repo="acme/busy"),
            node("d", "In Progress", repo="acme/busy"),
        ]
        heads = next_queued(nodes, LABELS, repo=None)
        self.assertEqual([p.issue.issue_id for p in heads], ["b"])

    def test_filters_by_repo(self):
        nodes = [node("a", "To Do"), node("b", "To Do", repo="acme/other")]
        heads = next_queued(nodes, LABELS, repo="ACME/Other")
        self.assertEqual([p.issue.issue_id for p in heads], ["b"])

    def test_skips_blocked(self):
        nodes = [
            node("a", "To Do", created="2026-11-30T09:00:00.000Z", blockers=("PER-1",)),
            node("b", "To Do", created="2026-11-30T11:00:00.000Z"),
        ]
        heads = next_queued(nodes, LABELS, repo=None)
        self.assertEqual([p.issue.issue_id for p in heads], ["b"])

    def test_ties_by_identifier(self):
        nodes = [node("b", "To Do"), node("a", "To Do")]
        heads = next_queued(nodes, LABELS, repo=None)
        self.assertEqual([p.issue.issue_id for p in heads], ["a"])


class TestQueuedComment(unittest.TestCase):
    def test_comment_id_is_stable_uuid4(self):
        first = queued_comment_id("issue-1")
        self.assertEqual(first, queued_comment_id("issue-1"))
        self.assertEqual(uuid.UUID(first).version, 4)
        self.assertNotEqual(first, blocked_comment_id("issue-1"))
        self.assertNotEqual(first, queued_comment_id("issue-2"))

    def test_render_names_holder_and_how_to_free(self):
        text = render_queued_comment(
            "acme/app", [Blocker("PER-1", "Login", "In Progress", "https://l/1")]
        )
        self.assertIn("acme/app", text)
        self.assertIn("[PER-1](https://l/1)", text)
        self.assertIn("mova", text)
        self.assertNotIn("voltou para To Do", text)

    def test_render_requeued_says_moved_back_to_todo(self):
        holders = [Blocker("PER-1", "Login", "In Progress", "https://l/1")]
        text = render_queued_comment("acme/app", holders, requeued=True)
        self.assertIn("voltou para To Do", text)
        self.assertIn("[PER-1](https://l/1)", text)


if __name__ == "__main__":
    unittest.main()
