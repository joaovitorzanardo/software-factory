import unittest
import uuid

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.models import (
    PendingIssue,
    PlanIssueInput,
    UnblockInput,
    UnblockResult,
)
from software_factory.orchestration.unblock_workflow import UnblockDependentsWorkflow


def pending(issue_id: str) -> PendingIssue:
    return PendingIssue(
        kind="plan",
        issue=PlanIssueInput(
            issue_id=issue_id, identifier=issue_id.upper(), title="t", description=None, url=None
        ),
        triggered_at="2026-11-16T10:00:00.000Z",
    )


class FakeActivities:
    def __init__(self, pendings: list[PendingIssue], starts: list[bool]) -> None:
        self.pendings = pendings
        self.starts = list(starts)
        self.list_inputs: list[UnblockInput] = []
        self.start_inputs: list[str] = []

    @activity.defn(name="list_unblocked_dependents")
    async def list_unblocked_dependents(self, request: UnblockInput) -> list[PendingIssue]:
        self.list_inputs.append(request)
        return self.pendings

    @activity.defn(name="start_missed_workflow")
    async def start_missed_workflow(self, item: PendingIssue) -> bool:
        self.start_inputs.append(item.issue.issue_id)
        return self.starts.pop(0)


class TestUnblockDependentsWorkflow(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, fake: FakeActivities) -> UnblockResult:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[UnblockDependentsWorkflow],
                activities=[fake.list_unblocked_dependents, fake.start_missed_workflow],
            ):
                return await env.client.execute_workflow(
                    UnblockDependentsWorkflow.run,
                    UnblockInput(issue_id="issue-1", trigger_labels=("bug", "feature")),
                    id=f"unblock-dependents-{uuid.uuid4()}",
                    task_queue=task_queue,
                )

    async def test_starts_unblocked_and_counts_skipped(self) -> None:
        fake = FakeActivities([pending("issue-20"), pending("issue-21")], [True, False])
        result = await self.run_workflow(fake)
        self.assertEqual(result, UnblockResult(started=["plan-issue-issue-20"], skipped=1))
        self.assertEqual(fake.start_inputs, ["issue-20", "issue-21"])
        self.assertEqual(
            fake.list_inputs, [UnblockInput(issue_id="issue-1", trigger_labels=("bug", "feature"))]
        )

    async def test_no_dependents(self) -> None:
        result = await self.run_workflow(FakeActivities([], []))
        self.assertEqual(result, UnblockResult(started=[], skipped=0))
