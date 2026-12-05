"""Search attributes do estado da issue (PER-27)."""

import asyncio
import time
import unittest
import uuid

from temporalio import workflow
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.issue_state import (
    ACTIVITY,
    ATTEMPT,
    IDENTIFIER,
    OUTCOME,
    STAGE,
    WAITING,
    WAITING_REASON,
    plan_outcome,
    publish_activity,
    publish_attempt,
    publish_outcome,
    publish_start,
    publish_waiting,
    register_search_attributes,
)
from software_factory.orchestration.models import PlanResult


@workflow.defn
class _PublishWaitingWorkflow:
    @workflow.run
    async def run(self) -> None:
        publish_start("ABC-1", "implement")
        publish_attempt(2)
        publish_activity("implement_plan")
        publish_waiting("decision")


@workflow.defn
class _PublishOutcomeWorkflow:
    @workflow.run
    async def run(self) -> None:
        publish_waiting("decision")
        publish_outcome("failed")


@workflow.defn
class _HoldWaitingWorkflow:
    @workflow.run
    async def run(self) -> None:
        publish_waiting("fix_limit")
        await workflow.wait_condition(lambda: False)


class TestPlanOutcome(unittest.TestCase):
    def test_priority_and_values(self) -> None:
        self.assertEqual(plan_outcome(PlanResult("ABC-1", blocked=("ABC-0",))), "blocked")
        self.assertEqual(
            plan_outcome(PlanResult("ABC-1", stopped=True, split=("ABC-2", "ABC-3"))), "stopped"
        )
        self.assertEqual(plan_outcome(PlanResult("ABC-1", split=("ABC-2", "ABC-3"))), "split")
        self.assertEqual(
            plan_outcome(PlanResult("ABC-1", delivered="https://x/pull/1")), "delivered"
        )
        self.assertEqual(plan_outcome(PlanResult("ABC-1", resumed="In Review")), "resumed")
        self.assertEqual(plan_outcome(PlanResult("ABC-1", plan="p")), "planned")


class TestRegister(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.env = await WorkflowEnvironment.start_time_skipping()
        self.addAsyncCleanup(self.env.shutdown)

    async def test_register_twice_is_idempotent(self) -> None:
        await register_search_attributes(self.env.client)
        await register_search_attributes(self.env.client)

    async def _run(self, wf):
        await register_search_attributes(self.env.client)
        queue = f"q-{uuid.uuid4()}"
        async with Worker(self.env.client, task_queue=queue, workflows=[wf]):
            handle = await self.env.client.start_workflow(
                wf.run, id=f"wf-{uuid.uuid4()}", task_queue=queue
            )
            await handle.result()
        return (await handle.describe()).typed_search_attributes

    async def test_publish_after_register(self) -> None:
        attrs = await self._run(_PublishWaitingWorkflow)
        self.assertEqual(attrs.get(IDENTIFIER), "ABC-1")
        self.assertEqual(attrs.get(STAGE), "implement")
        self.assertEqual(attrs.get(ATTEMPT), 2)
        self.assertEqual(attrs.get(ACTIVITY), "implement_plan")
        self.assertIs(attrs.get(WAITING), True)
        self.assertEqual(attrs.get(WAITING_REASON), "decision")

    async def test_outcome_clears_waiting(self) -> None:
        attrs = await self._run(_PublishOutcomeWorkflow)
        self.assertIs(attrs.get(WAITING), False)
        self.assertIsNone(attrs.get(WAITING_REASON))
        self.assertEqual(attrs.get(OUTCOME), "failed")


class TestVisibility(unittest.IsolatedAsyncioTestCase):
    async def _ids(self, client, query: str, expected: set[str]) -> set[str]:
        deadline = time.monotonic() + 5
        found: set[str] = set()
        while time.monotonic() < deadline:
            found = {w.id async for w in client.list_workflows(query)}
            if found == expected:
                break
            await asyncio.sleep(0.2)
        return found

    async def test_list_by_waiting_and_outcome(self) -> None:
        async with await WorkflowEnvironment.start_local() as env:
            client = env.client
            await register_search_attributes(client)
            queue = f"q-{uuid.uuid4()}"
            waiting_id, failed_id = f"w-{uuid.uuid4()}", f"f-{uuid.uuid4()}"
            async with Worker(
                client,
                task_queue=queue,
                workflows=[_HoldWaitingWorkflow, _PublishOutcomeWorkflow],
            ):
                await client.start_workflow(
                    _HoldWaitingWorkflow.run, id=waiting_id, task_queue=queue
                )
                failed = await client.start_workflow(
                    _PublishOutcomeWorkflow.run, id=failed_id, task_queue=queue
                )
                await failed.result()
                self.assertEqual(
                    await self._ids(client, "FactoryWaiting = true", {waiting_id}), {waiting_id}
                )
                self.assertEqual(
                    await self._ids(client, 'FactoryOutcome = "failed"', {failed_id}),
                    {failed_id},
                )
