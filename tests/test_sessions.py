import asyncio
import unittest

from temporalio.api.enums.v1 import RetryState
from temporalio.exceptions import ActivityError, ApplicationError, CancelledError

from software_factory.orchestration.models import RepoTarget
from software_factory.orchestration.sessions import (
    SessionWorkflow,
    failure_message,
    format_question,
    is_cancellation,
)


def activity_error(cause: BaseException) -> ActivityError:
    error = ActivityError(
        "activity falhou",
        scheduled_event_id=1,
        started_event_id=2,
        identity="worker",
        activity_type="implement_fix",
        activity_id="1",
        retry_state=RetryState.RETRY_STATE_NON_RETRYABLE_FAILURE,
    )
    error.__cause__ = cause
    return error


class FormatQuestionTests(unittest.TestCase):
    def test_format_question_names_state(self) -> None:
        text = format_question("Q?", "In Review")
        self.assertIn("Q?", text)
        self.assertIn("Responda **nesta thread**", text)
        self.assertIn("Para parar, mova a issue para fora de In Review.", text)


class SessionTargetTests(unittest.TestCase):
    def test_target_before_resolution_fails_without_retry(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            SessionWorkflow().target
        self.assertTrue(ctx.exception.non_retryable)

    def test_target_after_resolution(self) -> None:
        session = SessionWorkflow()
        session._target = RepoTarget("acme/app", "pytest")
        self.assertEqual(session.target, RepoTarget("acme/app", "pytest"))


class CancellationTests(unittest.TestCase):
    def test_is_cancellation(self) -> None:
        self.assertTrue(is_cancellation(asyncio.CancelledError()))
        self.assertTrue(is_cancellation(CancelledError("cancelado")))
        self.assertTrue(is_cancellation(activity_error(CancelledError("cancelado"))))
        self.assertFalse(is_cancellation(activity_error(ApplicationError("falhou"))))
        self.assertFalse(is_cancellation(ApplicationError("falhou")))

    def test_failure_message_reraises_cancellation(self) -> None:
        error = activity_error(CancelledError("cancelado"))
        with self.assertRaises(ActivityError):
            failure_message(error)
        self.assertEqual(failure_message(activity_error(ApplicationError("falhou"))), "falhou")


if __name__ == "__main__":
    unittest.main()
