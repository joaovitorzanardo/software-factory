import unittest

from software_factory.config import DEFAULT_TRIGGER_LABELS
from software_factory.linear.events import (
    CommentReply,
    parse_issue,
    parse_reply,
    should_implement,
    should_review,
    should_process,
    should_release,
    should_release_on_label_or_remove,
    should_unblock,
)
from software_factory.orchestration.models import HumanAnswer
from tests.payloads import (
    BACKLOG,
    BUG,
    CANCELED,
    DONE,
    DOCS,
    FEATURE,
    TODO,
    TRIAGE,
    comment_payload,
    issue_payload,
)


def process(payload) -> bool:
    return should_process(payload, DEFAULT_TRIGGER_LABELS)


class TestShouldUnblock(unittest.TestCase):
    def test_unblock_on_entering_completed_state(self) -> None:
        self.assertTrue(
            should_unblock(issue_payload("update", updated_from={"stateId": "s-x"}, state=DONE))
        )

    def test_unblock_without_trigger_label(self) -> None:
        payload = issue_payload(
            "update", labels=[DOCS], updated_from={"stateId": "s-x"}, state=DONE
        )
        self.assertTrue(should_unblock(payload))

    def test_no_unblock_on_canceled(self) -> None:
        self.assertFalse(
            should_unblock(
                issue_payload("update", updated_from={"stateId": "s-x"}, state=CANCELED)
            )
        )

    def test_no_unblock_when_state_did_not_change(self) -> None:
        self.assertFalse(
            should_unblock(issue_payload("update", updated_from={"title": "x"}, state=DONE))
        )

    def test_no_unblock_on_create(self) -> None:
        self.assertFalse(should_unblock(issue_payload("create", state=DONE)))


class TestShouldProcess(unittest.TestCase):
    def test_create_with_feature(self) -> None:
        self.assertTrue(process(issue_payload(labels=[FEATURE])))

    def test_create_with_bug_lowercase(self) -> None:
        self.assertTrue(process(issue_payload(labels=[BUG, DOCS])))

    def test_create_without_trigger_label(self) -> None:
        self.assertFalse(process(issue_payload(labels=[DOCS])))
        self.assertFalse(process(issue_payload(labels=[])))

    def test_update_adding_trigger_label(self) -> None:
        payload = issue_payload(
            "update", labels=[DOCS, FEATURE], updated_from={"labelIds": [DOCS["id"]]}
        )
        self.assertTrue(process(payload))

    def test_update_label_already_present(self) -> None:
        payload = issue_payload(
            "update", labels=[FEATURE, DOCS], updated_from={"labelIds": [FEATURE["id"]]}
        )
        self.assertFalse(process(payload))

    def test_update_other_field(self) -> None:
        payload = issue_payload("update", labels=[FEATURE], updated_from={"title": "Antigo"})
        self.assertFalse(process(payload))

    def test_remove(self) -> None:
        self.assertFalse(process(issue_payload("remove", labels=[FEATURE])))

    def test_non_issue_type(self) -> None:
        self.assertFalse(process(issue_payload(labels=[FEATURE], type_="Comment")))

    def test_create_in_backlog_waits(self) -> None:
        self.assertFalse(process(issue_payload(labels=[FEATURE], state=BACKLOG)))

    def test_create_in_triage_waits(self) -> None:
        self.assertFalse(process(issue_payload(labels=[FEATURE], state=TRIAGE)))

    def test_create_in_todo(self) -> None:
        self.assertTrue(process(issue_payload(labels=[FEATURE], state=TODO)))

    def test_update_adding_label_in_backlog(self) -> None:
        payload = issue_payload(
            "update", labels=[FEATURE], updated_from={"labelIds": []}, state=BACKLOG
        )
        self.assertFalse(process(payload))

    def test_entered_todo_from_backlog(self) -> None:
        payload = issue_payload(
            "update", labels=[FEATURE], updated_from={"stateId": BACKLOG["id"]}, state=TODO
        )
        self.assertTrue(process(payload))

    def test_entered_todo_case_insensitive(self) -> None:
        state = {"id": "s-todo", "name": "to do", "type": "unstarted"}
        payload = issue_payload(
            "update", labels=[BUG], updated_from={"stateId": BACKLOG["id"]}, state=state
        )
        self.assertTrue(process(payload))

    def test_entered_todo_without_label(self) -> None:
        payload = issue_payload(
            "update", labels=[DOCS], updated_from={"stateId": BACKLOG["id"]}, state=TODO
        )
        self.assertFalse(process(payload))

    def test_todo_without_state_change(self) -> None:
        payload = issue_payload(
            "update", labels=[FEATURE], updated_from={"title": "x"}, state=TODO
        )
        self.assertFalse(process(payload))

    def test_label_added_and_moved_to_todo(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"labelIds": [], "stateId": BACKLOG["id"]},
            state=TODO,
        )
        self.assertTrue(process(payload))


IN_PROGRESS = {"id": "s1", "name": "In Progress"}


def implement(payload) -> bool:
    return should_implement(payload, DEFAULT_TRIGGER_LABELS)


class TestShouldImplement(unittest.TestCase):
    def test_moved_to_in_progress_with_label(self) -> None:
        upper = {**FEATURE, "name": "FEATURE"}
        payload = issue_payload(
            "update", labels=[upper], updated_from={"stateId": "s-old"}, state=IN_PROGRESS
        )
        self.assertTrue(implement(payload))
        lower = {"id": "s1", "name": "in progress"}
        payload = issue_payload(
            "update", labels=[BUG], updated_from={"stateId": "s-old"}, state=lower
        )
        self.assertTrue(implement(payload))

    def test_without_trigger_label(self) -> None:
        payload = issue_payload(
            "update", labels=[DOCS], updated_from={"stateId": "s-old"}, state=IN_PROGRESS
        )
        self.assertFalse(implement(payload))

    def test_other_state(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"stateId": "s-old"},
            state={"id": "s2", "name": "In Review"},
        )
        self.assertFalse(implement(payload))

    def test_state_not_changed(self) -> None:
        payload = issue_payload(
            "update", labels=[FEATURE], updated_from={"title": "Antigo"}, state=IN_PROGRESS
        )
        self.assertFalse(implement(payload))

    def test_create(self) -> None:
        self.assertFalse(implement(issue_payload(labels=[FEATURE], state=IN_PROGRESS)))

    def test_non_issue_type(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"stateId": "s-old"},
            state=IN_PROGRESS,
            type_="Comment",
        )
        self.assertFalse(implement(payload))

    def test_label_added_and_moved_is_planning(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"labelIds": [], "stateId": "s-old"},
            state=IN_PROGRESS,
        )
        self.assertTrue(process(payload))
        self.assertTrue(implement(payload))


def review(payload) -> bool:
    return should_review(payload, DEFAULT_TRIGGER_LABELS)


class TestShouldReview(unittest.TestCase):
    def test_should_review_on_in_review_with_label(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"stateId": "s-old"},
            state={"id": "s3", "name": "in review"},
        )
        self.assertTrue(review(payload))
        self.assertFalse(implement(payload))

    def test_should_review_ignores_without_state_change(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"title": "Antigo"},
            state={"id": "s3", "name": "In Review"},
        )
        self.assertFalse(review(payload))

    def test_should_review_ignores_without_label(self) -> None:
        payload = issue_payload(
            "update",
            labels=[DOCS],
            updated_from={"stateId": "s-old"},
            state={"id": "s3", "name": "In Review"},
        )
        self.assertFalse(review(payload))


def release(payload) -> bool:
    return should_release(payload, DEFAULT_TRIGGER_LABELS)


class TestShouldRelease(unittest.TestCase):
    def moved(self, state, labels=(FEATURE,), updated_from=None) -> dict:
        return issue_payload(
            "update",
            labels=list(labels),
            updated_from={"stateId": "s-old"} if updated_from is None else updated_from,
            state=state,
        )

    def test_release_on_done_with_label(self) -> None:
        self.assertTrue(release(self.moved(DONE)))

    def test_release_on_canceled_and_backlog(self) -> None:
        self.assertTrue(release(self.moved(CANCELED)))
        self.assertTrue(release(self.moved(BACKLOG)))

    def test_no_release_into_holding_state(self) -> None:
        self.assertFalse(release(self.moved({"id": "s3", "name": "in review", "type": "started"})))

    def test_no_release_without_label(self) -> None:
        self.assertFalse(release(self.moved(DONE, labels=(DOCS,))))

    def test_no_release_without_state_change(self) -> None:
        self.assertFalse(release(self.moved(DONE, updated_from={"title": "Antigo"})))


def departed(payload) -> bool:
    return should_release_on_label_or_remove(payload, DEFAULT_TRIGGER_LABELS)


IN_PROGRESS = {"id": "s-ip", "name": "In Progress", "type": "started"}


class TestShouldReleaseOnLabelOrRemove(unittest.TestCase):
    def unlabeled(self, state=IN_PROGRESS, labels=(DOCS,), previous=(FEATURE, DOCS)) -> dict:
        return issue_payload(
            "update",
            labels=list(labels),
            updated_from={"labelIds": [label["id"] for label in previous]},
            state=state,
        )

    def test_trigger_label_removed_in_holding_state(self) -> None:
        self.assertTrue(departed(self.unlabeled()))
        self.assertTrue(departed(self.unlabeled(state={"name": "in review", "type": "started"})))

    def test_label_removed_outside_holding_state(self) -> None:
        self.assertFalse(departed(self.unlabeled(state=TODO)))
        self.assertFalse(departed(self.unlabeled(state=DONE)))

    def test_still_has_trigger_label(self) -> None:
        self.assertFalse(departed(self.unlabeled(labels=(BUG,), previous=(FEATURE, BUG))))

    def test_label_added_is_not_release(self) -> None:
        self.assertFalse(departed(self.unlabeled(labels=(DOCS,), previous=())))

    def test_update_without_label_change(self) -> None:
        payload = issue_payload("update", labels=[DOCS], updated_from={"stateId": "s"}, state=IN_PROGRESS)
        self.assertFalse(departed(payload))

    def test_remove_with_trigger_label(self) -> None:
        self.assertTrue(departed(issue_payload("remove", labels=[FEATURE], state=IN_PROGRESS)))

    def test_remove_without_trigger_label(self) -> None:
        self.assertFalse(departed(issue_payload("remove", labels=[DOCS])))

    def test_remove_without_label_data_releases(self) -> None:
        payload = issue_payload("remove")
        del payload["data"]["labels"]
        del payload["data"]["labelIds"]
        self.assertTrue(departed(payload))

    def test_remove_without_id_is_ignored(self) -> None:
        self.assertFalse(departed({"type": "Issue", "action": "remove", "data": {}}))

    def test_other_types_ignored(self) -> None:
        self.assertFalse(departed(issue_payload("remove", labels=[FEATURE], type_="Comment")))


class TestParseIssue(unittest.TestCase):
    def test_parse(self) -> None:
        issue = parse_issue(issue_payload(labels=[FEATURE, DOCS]))
        self.assertEqual(issue.id, "issue-uuid")
        self.assertEqual(issue.identifier, "ENG-12")
        self.assertEqual(issue.title, "Título")
        self.assertEqual(issue.team_key, "ENG")
        self.assertEqual(issue.labels, ("Feature", "Docs"))
        self.assertEqual(issue.url, "https://linear.app/acme/issue/ENG-12/titulo")


if __name__ == "__main__":
    unittest.main()


class TestParseReply(unittest.TestCase):
    def test_parse_reply(self) -> None:
        self.assertEqual(
            parse_reply(comment_payload()),
            CommentReply("issue-uuid", HumanAnswer("question-1", "comment-1", "Use bcrypt")),
        )

    def test_ignores_top_level_comment(self) -> None:
        self.assertIsNone(parse_reply(comment_payload(parent_id=None)))

    def test_ignores_empty_body(self) -> None:
        self.assertIsNone(parse_reply(comment_payload(body="")))

    def test_ignores_update_and_issue_events(self) -> None:
        self.assertIsNone(parse_reply(comment_payload(action="update")))
        self.assertIsNone(parse_reply(issue_payload(labels=[FEATURE])))
