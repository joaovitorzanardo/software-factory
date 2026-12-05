import asyncio
import unittest
import uuid

from temporalio import activity, workflow
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

from tests.cancellation import cancel_after, heartbeat_until_cancelled
from tests.temporal_env import SharedTemporalTestCase

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.metadata_reporting import record_issue, record_pull
    from software_factory.orchestration.models import (
        PR_OPEN,
        IssueRecordRequest,
        PullRecord,
        RepoTarget,
    )

TARGET = RepoTarget("acme/app", "pytest")


@workflow.defn
class RecordWorkflow:
    @workflow.run
    async def run(self, mode: str) -> str:
        await record_issue("i1", target=TARGET, blocked_by=(), started=True)
        await record_pull(PullRecord("i1", "u", PR_OPEN))
        return "ok"


class FakeActivities:
    def __init__(self, fail: bool = False, wait: asyncio.Event | None = None) -> None:
        self.issues: list[IssueRecordRequest] = []
        self.pulls: list[PullRecord] = []
        self.fail = fail
        self.wait = wait

    @activity.defn(name="record_issue")
    async def record_issue(self, request: IssueRecordRequest) -> None:
        if self.fail:
            raise ApplicationError("não achou", non_retryable=True)
        if self.wait is not None:
            await heartbeat_until_cancelled(self.wait)
        self.issues.append(request)

    @activity.defn(name="record_pull")
    async def record_pull(self, record: PullRecord) -> None:
        if self.fail:
            raise ApplicationError("db travado", non_retryable=True)
        self.pulls.append(record)


class TestMetadataReporting(SharedTemporalTestCase):
    async def test_records_issue_request(self) -> None:
        fake = FakeActivities()
        task_queue = f"test-{uuid.uuid4()}"
        async with Worker(
            self.client,
            task_queue=task_queue,
            workflows=[RecordWorkflow],
            activities=[fake.record_issue, fake.record_pull],
        ):
            result = await self.client.execute_workflow(
                RecordWorkflow.run, "x", id=f"rec-{uuid.uuid4()}", task_queue=task_queue
            )
        self.assertEqual(result, "ok")
        self.assertEqual(fake.issues, [IssueRecordRequest("i1", TARGET, (), True)])
        self.assertEqual(fake.pulls, [PullRecord("i1", "u", PR_OPEN)])

    async def test_record_metadata_failure_does_not_break_workflow(self) -> None:
        fake = FakeActivities(fail=True)
        task_queue = f"test-{uuid.uuid4()}"
        async with Worker(
            self.client,
            task_queue=task_queue,
            workflows=[RecordWorkflow],
            activities=[fake.record_issue, fake.record_pull],
        ):
            result = await self.client.execute_workflow(
                RecordWorkflow.run, "x", id=f"rec-{uuid.uuid4()}", task_queue=task_queue
            )
        self.assertEqual(result, "ok")

    async def test_cancellation_propagates(self) -> None:
        started = asyncio.Event()
        fake = FakeActivities(wait=started)
        task_queue = f"test-{uuid.uuid4()}"
        async with self.isolated_client() as client:
            async with Worker(
                client,
                task_queue=task_queue,
                workflows=[RecordWorkflow],
                activities=[fake.record_issue, fake.record_pull],
            ):
                error = await cancel_after(
                    client, RecordWorkflow.run, "x", f"rec-{uuid.uuid4()}", task_queue, started
                )
        from temporalio.exceptions import CancelledError

        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.pulls, [])


if __name__ == "__main__":
    unittest.main()
