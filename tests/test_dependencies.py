import unittest
import uuid

from software_factory.orchestration.dependencies import (
    blocked_comment_id,
    blocker_completion_times,
    render_blocked_comment,
    unfinished_blockers,
)
from software_factory.orchestration.models import Blocker

_STATE_NAMES = {"started": "In Progress", "completed": "Done", "canceled": "Canceled"}


def rel(identifier, state_type, type_="blocks", completed_at=None):
    return {
        "type": type_,
        "issue": {
            "identifier": identifier,
            "title": f"Título {identifier}",
            "url": f"https://linear.app/x/{identifier}",
            "completedAt": completed_at,
            "state": {"name": _STATE_NAMES.get(state_type.lower(), state_type), "type": state_type},
        },
    }


class DependenciesTest(unittest.TestCase):
    def test_open_blocker_is_unfinished(self) -> None:
        self.assertEqual(
            unfinished_blockers([rel("ENG-1", "started")]),
            [Blocker("ENG-1", "Título ENG-1", "In Progress", "https://linear.app/x/ENG-1")],
        )

    def test_completed_blocker_is_finished(self) -> None:
        self.assertEqual(unfinished_blockers([rel("ENG-1", "completed")]), [])

    def test_canceled_blocker_still_blocks(self) -> None:
        self.assertEqual([b.identifier for b in unfinished_blockers([rel("ENG-1", "canceled")])], ["ENG-1"])

    def test_ignores_non_blocks_relations(self) -> None:
        self.assertEqual(unfinished_blockers([rel("ENG-1", "started", type_="related")]), [])

    def test_state_type_case_insensitive(self) -> None:
        self.assertEqual(unfinished_blockers([rel("ENG-1", "Completed")]), [])

    def test_keeps_received_order(self) -> None:
        got = unfinished_blockers([rel("ENG-2", "started"), rel("ENG-1", "started")])
        self.assertEqual([b.identifier for b in got], ["ENG-2", "ENG-1"])

    def test_completion_times(self) -> None:
        relations = [
            rel("ENG-1", "completed", completed_at="2026-11-20T10:00:00.000Z"),
            rel("ENG-2", "started"),
            rel("ENG-3", "completed", type_="related", completed_at="2026-11-21T10:00:00.000Z"),
        ]
        self.assertEqual(blocker_completion_times(relations), ["2026-11-20T10:00:00.000Z"])

    def test_comment_id_is_stable_uuid4(self) -> None:
        self.assertEqual(blocked_comment_id("issue-1"), blocked_comment_id("issue-1"))
        self.assertNotEqual(blocked_comment_id("issue-1"), blocked_comment_id("issue-2"))
        self.assertEqual(uuid.UUID(blocked_comment_id("issue-1")).version, 4)

    def test_comment_lists_blockers_and_how_to_unblock(self) -> None:
        body = render_blocked_comment([Blocker("ENG-1", "Login", "Canceled", "https://linear.app/x/ENG-1")])
        self.assertIn("**software-factory está esperando dependências.**", body)
        self.assertIn("[ENG-1](https://linear.app/x/ENG-1) Login — Canceled", body)
        self.assertIn("remova a relação", body)
        self.assertIn("de volta para To Do", body)

    def test_comment_without_url_uses_identifier_only(self) -> None:
        body = render_blocked_comment([Blocker("ENG-1", "Login", "Canceled", None)])
        self.assertIn("- ENG-1 Login — Canceled", body)
        self.assertNotIn("[ENG-1]", body)


if __name__ == "__main__":
    unittest.main()
