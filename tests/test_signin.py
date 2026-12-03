import unittest
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from software_factory.providers.signin import (
    PendingSignIns,
    RETENTION,
    SignInResult,
    SignInState,
)

T0 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@dataclass
class FakeFlow:
    provider: str
    expires_at: datetime = T0 + timedelta(minutes=10)

    def describe(self):
        return {}


class PendingSignInsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = T0
        self.pending = PendingSignIns(clock=lambda: self.now)

    async def test_open_then_find(self):
        entry = await self.pending.open(FakeFlow("claude"))
        self.assertIs(await self.pending.find("claude", entry.id), entry)
        self.assertIsNone(entry.outcome)

    async def test_find_wrong_provider_is_none(self):
        entry = await self.pending.open(FakeFlow("claude"))
        self.assertIsNone(await self.pending.find("codex", entry.id))
        self.assertIsNone(await self.pending.find("claude", "outro"))

    async def test_open_replaces_same_provider(self):
        old = await self.pending.open(FakeFlow("claude"))
        other = await self.pending.open(FakeFlow("codex"))
        new = await self.pending.open(FakeFlow("claude"))
        self.assertIsNone(await self.pending.find("claude", old.id))
        self.assertIs(await self.pending.find("claude", new.id), new)
        self.assertIs(await self.pending.find("codex", other.id), other)

    async def test_kept_until_retention_then_dropped(self):
        flow = FakeFlow("claude")
        entry = await self.pending.open(flow)
        self.now = flow.expires_at + timedelta(minutes=9)
        self.assertIs(await self.pending.find("claude", entry.id), entry)
        self.now = flow.expires_at + RETENTION
        self.assertIsNone(await self.pending.find("claude", entry.id))

    async def test_cancel(self):
        entry = await self.pending.open(FakeFlow("claude"))
        self.assertTrue(await self.pending.cancel("claude", entry.id))
        self.assertIsNone(await self.pending.find("claude", entry.id))
        self.assertFalse(await self.pending.cancel("claude", entry.id))

    async def test_cancel_wrong_provider_keeps_entry(self):
        entry = await self.pending.open(FakeFlow("claude"))
        self.assertFalse(await self.pending.cancel("codex", entry.id))
        self.assertIs(await self.pending.find("claude", entry.id), entry)

    async def test_ids_are_random_and_long(self):
        a = await self.pending.open(FakeFlow("claude"))
        b = await self.pending.open(FakeFlow("codex"))
        self.assertNotEqual(a.id, b.id)
        self.assertGreaterEqual(len(a.id), 20)

    def test_result_repr_hides_credential(self):
        result = SignInResult(SignInState.CONNECTED, credential="segredo")
        self.assertNotIn("segredo", repr(result))


if __name__ == "__main__":
    unittest.main()
