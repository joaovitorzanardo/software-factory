import tempfile
import unittest
from pathlib import Path

from temporalio.testing import ActivityEnvironment

from software_factory.orchestration.event_activities import EventActivities
from software_factory.orchestration.event_store import EventStore
from software_factory.orchestration.models import ExecutionEvent


class RecordEventTest(unittest.IsolatedAsyncioTestCase):
    async def test_record_event_writes_to_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = EventStore(str(Path(tmp) / "t.db"))
            event = ExecutionEvent(
                key="k1",
                issue_id="issue-1",
                workflow_id="wf-1",
                run_id="run-1",
                level="INFO",
                kind="merged",
                text="Squash merge da PR x",
                created_at="2026-12-05T10:00:00+00:00",
            )
            await ActivityEnvironment().run(EventActivities(store).record_event, event)
            rows = store.issue_events("issue-1")
        self.assertEqual([row["key"] for row in rows], ["k1"])


if __name__ == "__main__":
    unittest.main()
