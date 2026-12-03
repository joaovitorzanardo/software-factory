import unittest
from datetime import UTC, datetime, timedelta

from software_factory.providers.base import LimitReason
from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.limit_store import ProviderLimit
from software_factory.providers.selection import choose_provider

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)
FAILOVER = ProviderConfig("claude", "codex", True)


def ts(moment: datetime) -> int:
    return int(moment.timestamp())


def limit(provider: str, resets_at: datetime | None = None, detected: datetime = NOW) -> ProviderLimit:
    reason = LimitReason.FIVE_HOUR if resets_at else LimitReason.API_CREDIT
    return ProviderLimit(provider, reason, ts(resets_at) if resets_at else None, detected)


def usable(provider: str) -> bool:
    return True


class ChooseProviderTest(unittest.TestCase):
    def test_primary_without_limit_is_chosen(self) -> None:
        choice = choose_provider(FAILOVER, {}, NOW, usable=usable)
        self.assertEqual(choice.provider, "claude")
        self.assertIsNone(choice.failover_from)

    def test_failover_to_fallback_when_primary_limited(self) -> None:
        limits = {"claude": limit("claude", NOW + timedelta(hours=2))}
        choice = choose_provider(FAILOVER, limits, NOW, usable=usable)
        self.assertEqual(choice.provider, "codex")
        self.assertEqual(choice.failover_from, "claude")
        self.assertEqual(choice.blocked, ("claude",))

    def test_failover_off_waits_for_primary(self) -> None:
        config = ProviderConfig("claude", "codex", False)
        limits = {"claude": limit("claude", NOW + timedelta(hours=2))}
        choice = choose_provider(config, limits, NOW, usable=usable)
        self.assertIsNone(choice.provider)
        self.assertIsNone(choice.failover_from)
        self.assertEqual(choice.resets_at, ts(NOW + timedelta(hours=2)))
        self.assertEqual(choice.blocked, ("claude",))
        self.assertFalse(choice.credit_retry)

    def test_both_limited_resume_at_earliest_reset(self) -> None:
        limits = {
            "claude": limit("claude", NOW + timedelta(hours=5)),
            "codex": limit("codex", NOW + timedelta(hours=1)),
        }
        choice = choose_provider(FAILOVER, limits, NOW, usable=usable)
        self.assertIsNone(choice.provider)
        self.assertEqual(choice.resets_at, ts(NOW + timedelta(hours=1)))
        self.assertEqual(choice.blocked, ("claude", "codex"))
        self.assertFalse(choice.credit_retry)

    def test_expired_limit_returns_to_primary(self) -> None:
        limits = {"claude": limit("claude", NOW - timedelta(minutes=1))}
        choice = choose_provider(FAILOVER, limits, NOW, usable=usable)
        self.assertEqual(choice.provider, "claude")
        self.assertIsNone(choice.failover_from)

    def test_limit_without_reset_blocks_for_credit_retry_interval(self) -> None:
        config = ProviderConfig("claude")
        recent = {"claude": limit("claude", detected=NOW - timedelta(minutes=29))}
        choice = choose_provider(config, recent, NOW, usable=usable)
        self.assertIsNone(choice.provider)
        self.assertIsNone(choice.resets_at)
        self.assertTrue(choice.credit_retry)
        old = {"claude": limit("claude", detected=NOW - timedelta(minutes=30))}
        self.assertEqual(choose_provider(config, old, NOW, usable=usable).provider, "claude")
        # Com failover ligado, o primário volta a ser testado depois do intervalo.
        self.assertEqual(choose_provider(FAILOVER, old, NOW, usable=usable).provider, "claude")

    def test_unusable_fallback_is_not_eligible(self) -> None:
        limits = {"claude": limit("claude", NOW + timedelta(hours=2))}
        choice = choose_provider(FAILOVER, limits, NOW, usable=lambda p: p != "codex")
        self.assertIsNone(choice.provider)
        self.assertEqual(choice.blocked, ("claude",))
        self.assertEqual(choice.resets_at, ts(NOW + timedelta(hours=2)))

    def test_usable_is_not_consulted_for_primary(self) -> None:
        asked: list[str] = []

        def track(provider: str) -> bool:
            asked.append(provider)
            return True

        choose_provider(FAILOVER, {}, NOW, usable=track)
        self.assertNotIn("claude", asked)

    def test_credit_retry_when_some_blocked_provider_has_no_reset(self) -> None:
        limits = {
            "claude": limit("claude"),
            "codex": limit("codex", NOW + timedelta(hours=3)),
        }
        choice = choose_provider(FAILOVER, limits, NOW, usable=usable)
        self.assertIsNone(choice.provider)
        self.assertEqual(choice.resets_at, ts(NOW + timedelta(hours=3)))
        self.assertTrue(choice.credit_retry)


if __name__ == "__main__":
    unittest.main()
