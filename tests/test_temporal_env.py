import asyncio
import unittest
import uuid
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.exceptions import CancelledError
from temporalio.worker import Worker
from temporalio.workflow import ActivityCancellationType

from tests.cancellation import cancel_after, heartbeat_until_cancelled
from tests.temporal_env import SharedTemporalTestCase


@workflow.defn(sandboxed=False)
class Forever:
    @workflow.run
    async def run(self) -> None:
        while True:
            await workflow.sleep(timedelta(minutes=1))


@workflow.defn(sandboxed=False)
class SleepDays:
    @workflow.run
    async def run(self) -> str:
        await workflow.sleep(timedelta(days=3))
        return "ok"


class HeartbeatForever:
    def __init__(self, started: asyncio.Event) -> None:
        self.started = started

    @activity.defn(name="heartbeat_forever")
    async def run(self) -> None:
        await heartbeat_until_cancelled(self.started)


@workflow.defn(sandboxed=False)
class TryCancel:
    @workflow.run
    async def run(self, _: None) -> None:
        await workflow.execute_activity(
            "heartbeat_forever",
            start_to_close_timeout=timedelta(minutes=1),
            heartbeat_timeout=timedelta(seconds=30),
            cancellation_type=ActivityCancellationType.TRY_CANCEL,
        )


class TestSharedTemporalTestCase(SharedTemporalTestCase):
    # Os nomes fixam a ordem alfabética: test_a deixa um workflow vivo e
    # test_b depende do time-skipping depois dele; test_c cancela um workflow
    # com a activity ainda em voo e test_d depende do time-skipping depois dele.

    async def test_a_leaves_workflow_running(self) -> None:
        task_queue = f"test-{uuid.uuid4()}"
        async with Worker(self.client, task_queue=task_queue, workflows=[Forever]):
            await self.client.start_workflow(
                Forever.run, id=f"forever-{uuid.uuid4()}", task_queue=task_queue
            )
            await asyncio.sleep(0.2)

    async def test_b_time_skipping_after_leftover(self) -> None:
        task_queue = f"test-{uuid.uuid4()}"
        async with Worker(self.client, task_queue=task_queue, workflows=[SleepDays]):
            result = await asyncio.wait_for(
                self.client.execute_workflow(
                    SleepDays.run, id=f"sleep-{uuid.uuid4()}", task_queue=task_queue
                ),
                timeout=10,
            )
        self.assertEqual(result, "ok")

    async def test_c_cancel_leaves_activity_in_flight(self) -> None:
        started = asyncio.Event()
        fake = HeartbeatForever(started)
        async with self.isolated_client() as client:
            task_queue = f"test-{uuid.uuid4()}"
            async with Worker(
                client, task_queue=task_queue, workflows=[TryCancel], activities=[fake.run]
            ):
                error = await cancel_after(
                    client, TryCancel.run, None, f"cancel-{uuid.uuid4()}", task_queue, started
                )
        self.assertIsInstance(error.cause, CancelledError)

    async def test_d_time_skipping_after_cancelled_activity(self) -> None:
        await self.test_b_time_skipping_after_leftover()

    async def test_isolated_client_uses_another_server(self) -> None:
        async with self.isolated_client() as client:
            self.assertNotEqual(client.service_client, self.client.service_client)

    async def test_shares_the_class_server(self) -> None:
        self.assertIs(self.env, type(self).env)
        self.assertEqual(self.client.service_client, self.env.client.service_client)


if __name__ == "__main__":
    unittest.main()
