import unittest
import uuid
from asyncio import CancelledError
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError
from temporalio.worker import Worker

from tests.temporal_env import SharedTemporalTestCase

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.event_reporting import record_event, record_failure
    from software_factory.orchestration.models import EventKind, EventLevel, ExecutionEvent


@workflow.defn
class RecordWorkflow:
    @workflow.run
    async def run(self, mode: str) -> str:
        if mode == "explicit":
            return await record_event(
                "i1", EventKind.STOPPED, EventLevel.INFO, "x", workflow_id="plan-issue-x"
            )
        if mode == "long":
            return await record_event(
                "i1", EventKind.FAILURE, EventLevel.ERROR, "a" * 5000, detail="d" * 9000
            )
        if mode == "failure":
            try:
                await workflow.execute_activity(
                    "clone_branch",
                    start_to_close_timeout=timedelta(seconds=5),
                    retry_policy=RetryPolicy(maximum_attempts=1),
                )
            except ActivityError as error:
                await record_failure("i1", error)
            return ""
        if mode == "cancel":
            await record_failure("i1", CancelledError("x"))
            return ""
        return await record_event("i1", EventKind.MERGED, EventLevel.INFO, "ok")


class FakeActivities:
    def __init__(self, record_error: bool = False) -> None:
        self.events: list[ExecutionEvent] = []
        self.record_error = record_error

    @activity.defn(name="record_event")
    async def record_event(self, event: ExecutionEvent) -> None:
        if self.record_error:
            raise ApplicationError("db travado", non_retryable=True)
        self.events.append(event)

    @activity.defn(name="clone_branch")
    async def clone_branch(self) -> None:
        raise ApplicationError("remote branch factory/INF-54 not found", non_retryable=True)


class TestEventReporting(SharedTemporalTestCase):
    async def run_workflow(self, mode: str, fake: FakeActivities) -> tuple[str, str]:
        task_queue = f"test-{uuid.uuid4()}"
        async with Worker(
            self.client,
            task_queue=task_queue,
            workflows=[RecordWorkflow],
            activities=[fake.record_event, fake.clone_branch],
        ):
            wf_id = f"record-{uuid.uuid4()}"
            result = await self.client.execute_workflow(
                RecordWorkflow.run, mode, id=wf_id, task_queue=task_queue
            )
            handle = self.client.get_workflow_handle(wf_id)
            return result, (await handle.describe()).run_id

    async def test_record_event_fills_workflow_fields(self) -> None:
        fake = FakeActivities()
        key, run_id = await self.run_workflow("plain", fake)
        (event,) = fake.events
        self.assertEqual(event.key, key)
        self.assertTrue(event.workflow_id.startswith("record-"))
        self.assertEqual(event.run_id, run_id)
        self.assertIn("T", event.created_at)

    async def test_record_event_with_explicit_workflow_id_has_no_run(self) -> None:
        fake = FakeActivities()
        await self.run_workflow("explicit", fake)
        (event,) = fake.events
        self.assertEqual(event.workflow_id, "plan-issue-x")
        self.assertIsNone(event.run_id)

    async def test_record_event_failure_only_logs(self) -> None:
        fake = FakeActivities(record_error=True)
        key, _ = await self.run_workflow("plain", fake)
        self.assertTrue(key)
        self.assertEqual(fake.events, [])

    async def test_record_failure_from_activity_error(self) -> None:
        fake = FakeActivities()
        await self.run_workflow("failure", fake)
        (event,) = fake.events
        self.assertEqual(event.activity, "clone_branch")
        self.assertEqual(event.level, "ERROR")
        self.assertEqual(event.kind, "failure")
        self.assertIn("remote branch factory/INF-54 not found", event.text)

    async def test_record_failure_ignores_cancellation(self) -> None:
        fake = FakeActivities()
        await self.run_workflow("cancel", fake)
        self.assertEqual(fake.events, [])

    async def test_text_is_capped(self) -> None:
        fake = FakeActivities()
        await self.run_workflow("long", fake)
        (event,) = fake.events
        self.assertEqual(len(event.text), 2000)
        self.assertEqual(len(event.detail or ""), 8000)


if __name__ == "__main__":
    unittest.main()
