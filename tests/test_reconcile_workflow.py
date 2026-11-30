import unittest
import uuid

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.models import (
    PendingIssue,
    PlanIssueInput,
    ReconcileInput,
    ReconcileResult,
    RepoQueueRequest,
)
from software_factory.orchestration.reconcile_workflow import ReconcileIssuesWorkflow


def pending(kind: str, issue_id: str) -> PendingIssue:
    return PendingIssue(
        kind=kind,
        issue=PlanIssueInput(
            issue_id=issue_id, identifier=issue_id.upper(), title="t", description=None, url=None
        ),
        triggered_at="2026-11-16T10:00:00.000Z",
    )


class FakeActivities:
    def __init__(
        self,
        pendings: list[PendingIssue],
        starts: list[bool],
        heads: list[PendingIssue] | None = None,
        head_starts: list[bool] | None = None,
    ) -> None:
        self.heads = heads or []
        self.head_starts = list(head_starts or [])
        self.head_requests: list[RepoQueueRequest] = []
        self.head_start_inputs: list[str] = []
        self.pendings = pendings
        self.starts = list(starts)
        self.list_inputs: list[ReconcileInput] = []
        self.start_inputs: list[str] = []

    @activity.defn(name="list_pending_issues")
    async def list_pending_issues(self, request: ReconcileInput) -> list[PendingIssue]:
        self.list_inputs.append(request)
        return self.pendings

    @activity.defn(name="start_missed_workflow")
    async def start_missed_workflow(self, item: PendingIssue) -> bool:
        self.start_inputs.append(item.issue.issue_id)
        return self.starts.pop(0)


    @activity.defn(name="list_queue_heads")
    async def list_queue_heads(self, request: RepoQueueRequest) -> list[PendingIssue]:
        self.head_requests.append(request)
        return self.heads

    @activity.defn(name="start_plan_workflow")
    async def start_plan_workflow(self, issue: PlanIssueInput) -> bool:
        self.head_start_inputs.append(issue.issue_id)
        return self.head_starts.pop(0)


class TestReconcileIssuesWorkflow(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, fake: FakeActivities) -> ReconcileResult:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[ReconcileIssuesWorkflow],
                activities=[
                    fake.list_pending_issues,
                    fake.start_missed_workflow,
                    fake.list_queue_heads,
                    fake.start_plan_workflow,
                ],
            ):
                return await env.client.execute_workflow(
                    ReconcileIssuesWorkflow.run,
                    ReconcileInput(trigger_labels=("bug", "feature")),
                    id=f"reconcile-{uuid.uuid4()}",
                    task_queue=task_queue,
                )

    async def test_starts_missed_and_counts_skipped(self) -> None:
        fake = FakeActivities(
            [pending("plan", "a"), pending("implement", "b"), pending("review", "c")],
            [True, False, True],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReconcileResult(started=["plan-issue-a", "review-issue-c"], skipped=1))
        self.assertEqual(fake.start_inputs, ["a", "b", "c"])
        self.assertEqual(fake.list_inputs, [ReconcileInput(trigger_labels=("bug", "feature"))])

    async def test_no_pending(self) -> None:
        result = await self.run_workflow(FakeActivities([], []))
        self.assertEqual(result, ReconcileResult(started=[], skipped=0))

    async def test_reconcile_advances_queue_of_all_repos(self) -> None:
        fake = FakeActivities(
            [pending("plan", "a")], [True], heads=[pending("plan", "h1"), pending("plan", "h2")],
            head_starts=[True, False],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(fake.head_requests, [RepoQueueRequest()])
        self.assertEqual(fake.head_start_inputs, ["h1", "h2"])
        self.assertEqual(
            result, ReconcileResult(started=["plan-issue-a", "plan-issue-h1"], skipped=1)
        )
