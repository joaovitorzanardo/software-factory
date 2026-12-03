import asyncio
import unittest
import uuid
from datetime import timedelta

from temporalio import workflow
from temporalio.worker import Worker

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


class TestSharedTemporalTestCase(SharedTemporalTestCase):
    # Os nomes fixam a ordem alfabética: test_a deixa um workflow vivo e
    # test_b depende do time-skipping depois dele.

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

    async def test_shares_the_class_server(self) -> None:
        self.assertIs(self.env, type(self).env)
        self.assertEqual(self.client.service_client, self.env.client.service_client)


if __name__ == "__main__":
    unittest.main()
