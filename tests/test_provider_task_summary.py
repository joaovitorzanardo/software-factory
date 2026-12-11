import unittest

from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.selection import ProviderChoice
from software_factory.providers.task_summary import (
    Impact,
    connector,
    disconnect_impact,
    task_summary,
)

CFG_ON = ProviderConfig("claude", "codex", True)
CFG_OFF = ProviderConfig("claude", "codex", False)


class TaskSummaryTests(unittest.TestCase):
    def test_primary_running(self) -> None:
        s = task_summary(CFG_ON, ProviderChoice("claude", None, None, False, ()), lambda p: True)
        self.assertEqual((s.state, s.active_provider, s.text), ("primary", "claude", "All tasks run on Claude Code."))
        self.assertEqual((s.failover_from, s.resumes_at), (None, None))

    def test_primary_without_credential_is_stopped_even_with_failover(self) -> None:
        s = task_summary(CFG_ON, ProviderChoice("claude", None, None, False, ()), lambda p: p != "claude")
        self.assertEqual((s.state, s.active_provider), ("stopped", None))
        self.assertEqual(s.text, "Tasks are stopped: connect Claude Code to run them.")

    def test_failover(self) -> None:
        s = task_summary(CFG_ON, ProviderChoice("codex", "claude", None, False, ("claude",)), lambda p: True)
        self.assertEqual((s.state, s.active_provider, s.failover_from), ("failover", "codex", "claude"))
        self.assertEqual(s.text, "Claude Code hit its usage limit, so tasks run on Codex.")

    def test_paused_carries_resumes_at(self) -> None:
        s = task_summary(CFG_ON, ProviderChoice(None, None, 1_800_000_000, False, ("claude", "codex")), lambda p: True)
        self.assertEqual((s.state, s.active_provider, s.resumes_at), ("paused", None, 1_800_000_000))
        self.assertEqual(s.text, "Tasks are paused: every provider in use hit its usage limit.")

    def test_disconnect_impact(self) -> None:
        self.assertEqual(disconnect_impact("claude", CFG_ON).code, "stops_tasks")
        self.assertEqual(
            disconnect_impact("claude", CFG_ON).text,
            "Tasks that use Claude Code will stop until you connect it again. "
            "Failover only switches to Codex on usage limits.",
        )
        self.assertNotIn("move", disconnect_impact("claude", CFG_ON).text)
        self.assertEqual(
            disconnect_impact("claude", CFG_OFF).text,
            "Failover is off. Tasks that use Claude Code will stop until you connect a provider again.",
        )
        self.assertEqual(disconnect_impact("codex", CFG_ON).code, "loses_failover")
        self.assertEqual(
            disconnect_impact("codex", CFG_ON).text,
            "Tasks keep running on Claude Code, but won't switch to Codex when Claude Code hits its usage limit.",
        )
        self.assertEqual(disconnect_impact("codex", CFG_OFF), Impact("none", "Tasks are not affected."))
        self.assertEqual(disconnect_impact("codex", ProviderConfig("claude")).code, "none")

    def test_connector(self) -> None:
        def all_usable(p: str) -> bool:
            return True

        on = connector(CFG_ON, all_usable)
        self.assertEqual(on.title, "If Claude Code hits its usage limit → switch to Codex")
        self.assertNotIn("error", on.title + on.detail)
        self.assertEqual(connector(CFG_OFF, all_usable).title, "Automatic failover is off")
        self.assertEqual(connector(ProviderConfig("claude"), all_usable).title, "No fallback provider")
        self.assertTrue(on.can_toggle and connector(ProviderConfig("claude"), all_usable).can_toggle)

    def test_connector_unavailable_without_the_other_provider(self) -> None:
        for config, can_toggle in ((CFG_OFF, False), (ProviderConfig("claude"), False), (CFG_ON, True)):
            c = connector(config, lambda p: p == "claude")
            self.assertEqual(
                (c.title, c.detail, c.can_toggle),
                ("Automatic failover is unavailable.", "Connect Codex to enable failover.", can_toggle),
            )

    def test_connector_ignores_a_disconnected_primary(self) -> None:
        self.assertTrue(connector(CFG_OFF, lambda p: p == "codex").can_toggle)


if __name__ == "__main__":
    unittest.main()
