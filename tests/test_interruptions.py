import unittest
from datetime import UTC, datetime, timedelta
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
    USAGE_LIMIT,
    USAGE_LIMIT_MARGIN,
    USAGE_LIMIT_MIN_WAIT,
    WORKER_DOWN,
    WORKER_SHUTDOWN,
    InterruptionPolicy,
    SessionInterruption,
    classify,
    session_interrupted_error,
    usage_limit_notice,
    usage_limit_wait,
)
from software_factory.providers.base import LimitReason, usage_limit_error
from tests.test_sessions import activity_error

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)


def limit_error(resets_at: int | None) -> ActivityError:
    return activity_error(usage_limit_error("claude", resets_at, "limite", reason=LimitReason.FIVE_HOUR))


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
        self.assertEqual((WORKER_DOWN.limit, WORKER_DOWN.wait(None, NOW)), (3, timedelta(0)))
        self.assertIsNone(WORKER_DOWN.notice)

    def test_usage_limit_has_own_counter_and_ceiling(self) -> None:
        self.assertEqual((USAGE_LIMIT.counter, USAGE_LIMIT.limit), ("usage_limit", 4))
        self.assertNotEqual(USAGE_LIMIT.counter, WORKER_DOWN.counter)

    def test_session_interruption_is_not_an_activity_error(self) -> None:
        error = SessionInterruption(WORKER_DOWN, activity_error(ApplicationError("x")))
        self.assertNotIsInstance(error, ActivityError)
        self.assertTrue(error.non_retryable)
        self.assertIs(error.policy, WORKER_DOWN)


class UsageLimitTests(unittest.TestCase):
    def test_provider_usage_limit_is_usage_limit(self) -> None:
        self.assertIs(classify(limit_error(1)), USAGE_LIMIT)

    def test_codex_usage_limit_is_usage_limit(self) -> None:
        error = usage_limit_error("codex", None, "x", reason=LimitReason.FIVE_HOUR)
        self.assertIs(classify(activity_error(error)), USAGE_LIMIT)

    def test_wait_until_reset_plus_margin(self) -> None:
        resets = int((NOW + timedelta(hours=2)).timestamp())
        self.assertEqual(usage_limit_wait(limit_error(resets), NOW), timedelta(hours=2, minutes=2))

    def test_wait_past_or_missing_resets_at_uses_minimum(self) -> None:
        self.assertEqual(
            usage_limit_wait(limit_error(int(NOW.timestamp()) - 60), NOW), timedelta(minutes=15)
        )
        self.assertEqual(usage_limit_wait(limit_error(None), NOW), timedelta(minutes=15))

    def test_wait_far_future_resets_at_uses_minimum(self) -> None:
        self.assertEqual(
            usage_limit_wait(limit_error(int(NOW.timestamp()) * 1000), NOW), timedelta(minutes=15)
        )

    def test_malformed_details_use_minimum(self) -> None:
        bad = activity_error(
            ApplicationError("x", "não é dict", type="ProviderUsageLimit", non_retryable=True)
        )
        self.assertEqual(usage_limit_wait(bad, NOW), timedelta(minutes=15))
        empty = activity_error(ApplicationError("x", type="ProviderUsageLimit"))
        self.assertEqual(usage_limit_wait(empty, NOW), timedelta(minutes=15))
        self.assertIn("conta do provedor", usage_limit_notice(empty, NOW, "review", NOW))

    def test_notice_shows_resume_time_in_alert_timezone(self) -> None:
        text = usage_limit_notice(limit_error(1), NOW + timedelta(hours=2), "implementação", NOW)
        self.assertIn("às 14:00 (America/Sao_Paulo)", text)  # 17:00 UTC = 14:00 BRT
        self.assertIn("sessão de implementação", text)
        self.assertIn("conta claude", text)
        self.assertIn("Retomo sozinho", text)

    def test_missing_tz_data_falls_back_to_utc(self) -> None:
        from zoneinfo import ZoneInfoNotFoundError

        with mock.patch.object(interruptions, "ZoneInfo", side_effect=ZoneInfoNotFoundError("x")):
            tz, name = interruptions._resume_timezone()
        self.assertEqual((tz, name), (UTC, "UTC"))

    def test_notice_other_day_shows_date(self) -> None:
        text = usage_limit_notice(limit_error(1), NOW + timedelta(days=1, hours=2), "review", NOW)
        self.assertIn("às 03/12 14:00", text)

    def test_notice_without_resets_at_says_so(self) -> None:
        text = usage_limit_notice(limit_error(None), NOW + timedelta(minutes=15), "review", NOW)
        self.assertIn("não informou o horário do reset", text)

    def test_notice_five_hour_says_window(self) -> None:
        text = usage_limit_notice(limit_error(1), NOW + timedelta(hours=2), "implementação", NOW)
        self.assertIn("parou no limite da janela de 5 horas da conta claude", text)

    def test_notice_old_error_without_reason_keeps_generic_text(self) -> None:
        old = activity_error(
            ApplicationError("x", {"provider": "claude", "resets_at": None}, type="ProviderUsageLimit")
        )
        text = usage_limit_notice(old, NOW + timedelta(minutes=15), "review", NOW)
        self.assertIn("parou no limite de uso da conta claude, que não informou", text)

    def test_seven_day_wait_goes_to_reset_and_notice_says_weekly(self) -> None:
        now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
        reset = now + timedelta(days=5)
        error = activity_error(
            usage_limit_error("claude", int(reset.timestamp()), "x", reason=LimitReason.SEVEN_DAY)
        )
        self.assertEqual(usage_limit_wait(error, now), reset + USAGE_LIMIT_MARGIN - now)
        self.assertIn("limite semanal da conta claude", usage_limit_notice(error, reset, "implementação", now))

    def test_api_credit_waits_minimum_and_notice_says_credit(self) -> None:
        error = activity_error(usage_limit_error("claude", None, "x", reason=LimitReason.API_CREDIT))
        self.assertEqual(usage_limit_wait(error, NOW), USAGE_LIMIT_MIN_WAIT)
        text = usage_limit_notice(error, NOW + USAGE_LIMIT_MIN_WAIT, "implementação", NOW)
        self.assertIn("crédito de API da conta claude acabou", text)
        self.assertIn("Tento de novo às", text)
        self.assertNotIn("não informou o horário do reset", text)


if __name__ == "__main__":
    unittest.main()
