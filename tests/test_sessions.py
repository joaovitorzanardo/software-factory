import asyncio
import unittest

from temporalio.api.enums.v1 import RetryState
from temporalio.exceptions import ActivityError, ApplicationError, CancelledError

from software_factory.orchestration.models import FixAttempt, RepoTarget, TestRunResult
from software_factory.orchestration.sessions import (
    SessionWorkflow,
    failure_message,
    format_question,
    is_cancellation,
    stagnant,
    stagnation_question,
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


def attempts(*signatures: str) -> list[FixAttempt]:
    return [FixAttempt(n, "a", "o", signature=sig) for n, sig in enumerate(signatures, 1)]


class StagnationTests(unittest.TestCase):
    def test_stagnant_needs_two_equal_signatures(self) -> None:
        self.assertFalse(stagnant(attempts("a")))
        self.assertTrue(stagnant(attempts("a", "a")))
        self.assertFalse(stagnant(attempts("a", "b")))
        self.assertFalse(stagnant(attempts("", "")))
        self.assertTrue(stagnant(attempts("a", "b", "b")))

    def test_stagnation_question_names_tests(self) -> None:
        last = FixAttempt(3, "causa X", "saída", summary="mexi em Y")
        tests = TestRunResult(False, "saída", ("t1", "t2"), "t1,t2#abc")
        text = stagnation_question(last, tests)
        for part in ("tentativas 2 e 3", "`t1`, `t2`", "causa X", "mexi em Y", "saída"):
            self.assertIn(part, text)
        bare = stagnation_question(last, TestRunResult(False, "saída", (), "#abc"))
        self.assertNotIn("testes `", bare)
        self.assertNotIn("(testes", bare)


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
