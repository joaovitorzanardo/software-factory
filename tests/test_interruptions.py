import unittest
from datetime import timedelta
from unittest import mock

from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    CancelledError,
    TimeoutError,
    TimeoutType,
)

from software_factory.orchestration import interruptions
from software_factory.orchestration.interruptions import (
    WORKER_DOWN,
    WORKER_SHUTDOWN,
    InterruptionPolicy,
    SessionInterruption,
    classify,
    session_interrupted_error,
)
from tests.test_sessions import activity_error


class ClassifyTests(unittest.TestCase):
    def test_heartbeat_timeout_is_worker_down(self) -> None:
        cause = TimeoutError("timeout", type=TimeoutType.HEARTBEAT, last_heartbeat_details=[])
        self.assertIs(classify(activity_error(cause)), WORKER_DOWN)

    def test_start_to_close_timeout_is_a_failure(self) -> None:
        cause = TimeoutError("timeout", type=TimeoutType.START_TO_CLOSE, last_heartbeat_details=[])
        self.assertIsNone(classify(activity_error(cause)))

    def test_session_interrupted_is_worker_shutdown(self) -> None:
        self.assertIs(classify(activity_error(session_interrupted_error())), WORKER_SHUTDOWN)

    def test_other_application_error_is_a_failure(self) -> None:
        self.assertIsNone(
            classify(activity_error(ApplicationError("claude falhou", non_retryable=True)))
        )

    def test_cancellation_is_never_an_interruption(self) -> None:
        always = InterruptionPolicy("any", "qualquer", detect=lambda e: True)
        self.assertIsNone(classify(activity_error(CancelledError("cancelado")), [always]))

    def test_reads_module_policies_at_call_time(self) -> None:
        fake = InterruptionPolicy("fake", "falso", detect=lambda e: True)
        with mock.patch.object(interruptions, "INTERRUPTION_POLICIES", (fake,)):
            self.assertIs(classify(activity_error(ApplicationError("x"))), fake)


class PolicyTests(unittest.TestCase):
    def test_worker_policies_share_the_counter(self) -> None:
        self.assertEqual(WORKER_DOWN.counter, WORKER_SHUTDOWN.counter)
        self.assertEqual((WORKER_DOWN.limit, WORKER_DOWN.wait(None)), (3, timedelta(0)))
        self.assertIsNone(WORKER_DOWN.notice)

    def test_session_interruption_is_not_an_activity_error(self) -> None:
        error = SessionInterruption(WORKER_DOWN, activity_error(ApplicationError("x")))
        self.assertNotIsInstance(error, ActivityError)
        self.assertTrue(error.non_retryable)
        self.assertIs(error.policy, WORKER_DOWN)


if __name__ == "__main__":
    unittest.main()
