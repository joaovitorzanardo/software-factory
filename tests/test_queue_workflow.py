import unittest
import uuid

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.models import (
    STATE_IN_PLANNING,
    STATE_IN_PROGRESS,
    STATE_TODO,
    AdvanceResult,
    Blocker,
    ClaimRepoInput,
    ClaimResult,
    MoveIssueRequest,
    PendingIssue,
    PlanIssueInput,
    RepoHolders,
    RepoQueueRequest,
)
from software_factory.orchestration.queue_workflow import (
    ADVANCE_ROUNDS,
    AdvanceRepoQueueWorkflow,
    ClaimRepoWorkflow,
    claim_workflow_id,
)


def plan_input(issue_id: str) -> PlanIssueInput:
    return PlanIssueInput(
        issue_id=issue_id, identifier=issue_id.upper(), title="t", description=None, url=None
    )


def pending(issue_id: str) -> PendingIssue:
    return PendingIssue(
        kind="plan", issue=plan_input(issue_id), triggered_at="2026-11-16T10:00:00.000Z"
    )


class FakeActivities:
    def __init__(
        self,
        holders: list[Blocker] | None = None,
        moved: bool = True,
        heads: list[PendingIssue] | None = None,
        starts: list[bool] | None = None,
        repo: str | None = "acme/app",
        issue_state: str | None = STATE_TODO,
    ) -> None:
        self.holders = holders or []
        self.issue_state = issue_state
        self.moved = moved
        self.heads = heads or []
        self.starts = list(starts or [])
        self.repo = repo
        self.holder_requests: list[RepoQueueRequest] = []
        self.head_requests: list[RepoQueueRequest] = []
        self.moves: list[MoveIssueRequest] = []
        self.started_inputs: list[str] = []
        self.repo_of_inputs: list[str] = []

    @activity.defn(name="list_repo_holders")
    async def list_repo_holders(self, request: RepoQueueRequest) -> RepoHolders:
        self.holder_requests.append(request)
        return RepoHolders(holders=tuple(self.holders), issue_state=self.issue_state)

    @activity.defn(name="list_queue_heads")
    async def list_queue_heads(self, request: RepoQueueRequest) -> list[PendingIssue]:
        self.head_requests.append(request)
        return self.heads

    @activity.defn(name="issue_repo_of")
    async def issue_repo_of(self, issue_id: str) -> str | None:
        self.repo_of_inputs.append(issue_id)
        return self.repo

    @activity.defn(name="start_plan_workflow")
    async def start_plan_workflow(self, issue: PlanIssueInput) -> bool:
        self.started_inputs.append(issue.issue_id)
        return self.starts.pop(0)

    @activity.defn(name="move_issue")
    async def move_issue(self, request: MoveIssueRequest) -> bool:
        self.moves.append(request)
        return self.moved

    def all(self) -> list:
        return [
            self.list_repo_holders,
            self.list_queue_heads,
            self.issue_repo_of,
            self.start_plan_workflow,
            self.move_issue,
        ]


class TestQueueWorkflows(unittest.IsolatedAsyncioTestCase):
    async def run_wf(self, fake: FakeActivities, run, arg):
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[ClaimRepoWorkflow, AdvanceRepoQueueWorkflow],
                activities=fake.all(),
            ):
                return await env.client.execute_workflow(
                    run, arg, id=f"wf-{uuid.uuid4()}", task_queue=task_queue
                )

    async def claim(self, fake: FakeActivities) -> ClaimResult:
        return await self.run_wf(
            fake, ClaimRepoWorkflow.run, ClaimRepoInput(issue=plan_input("issue-1"), repo="acme/app")
        )

    def test_claim_workflow_id_lowercases(self) -> None:
        self.assertEqual(claim_workflow_id("Acme/App"), "claim-repo-acme/app")

    async def test_claim_free_repo_moves_to_in_planning(self) -> None:
        fake = FakeActivities(moved=True)
        result = await self.claim(fake)
        self.assertEqual(result, ClaimResult(claimed=True, moved=True))
        self.assertEqual(
            fake.moves,
            [
                MoveIssueRequest(
                    "issue-1",
                    to_state=STATE_IN_PLANNING,
                    from_state=STATE_TODO,
                    require_states=(STATE_IN_PROGRESS,),
                )
            ],
        )

    async def test_claim_free_repo_not_moved(self) -> None:
        result = await self.claim(FakeActivities(moved=False))
        self.assertEqual(result, ClaimResult(claimed=True, moved=False))

    async def test_claim_busy_repo_does_not_move(self) -> None:
        holder = Blocker(identifier="PER-1", title="x", url="u", state="In Progress")
        fake = FakeActivities(holders=[holder])
        result = await self.claim(fake)
        self.assertEqual(result, ClaimResult(claimed=False, holders=(holder,)))
        self.assertEqual(fake.moves, [])

    async def test_claim_busy_repo_requeues_issue_in_holding_state(self) -> None:
        holder = Blocker(identifier="PER-1", title="x", url="u", state="In Progress")
        fake = FakeActivities(holders=[holder], issue_state="in review")
        result = await self.claim(fake)
        self.assertEqual(result, ClaimResult(claimed=False, holders=(holder,), requeued=True))
        self.assertEqual(
            fake.moves, [MoveIssueRequest("issue-1", to_state=STATE_TODO, from_state="in review")]
        )

    async def test_claim_busy_repo_requeue_skipped_by_guard(self) -> None:
        holder = Blocker(identifier="PER-1", title="x", url="u", state="In Progress")
        fake = FakeActivities(holders=[holder], issue_state=STATE_IN_PROGRESS, moved=False)
        result = await self.claim(fake)
        self.assertEqual(result, ClaimResult(claimed=False, holders=(holder,), requeued=False))
        self.assertEqual(len(fake.moves), 1)

    async def test_claim_busy_repo_unlisted_issue_does_not_move(self) -> None:
        holder = Blocker(identifier="PER-1", title="x", url="u", state="In Progress")
        fake = FakeActivities(holders=[holder], issue_state=None)
        result = await self.claim(fake)
        self.assertEqual(result, ClaimResult(claimed=False, holders=(holder,)))
        self.assertEqual(fake.moves, [])

    async def test_claim_passes_issue_as_excluded(self) -> None:
        fake = FakeActivities()
        await self.claim(fake)
        self.assertEqual(
            fake.holder_requests, [RepoQueueRequest("acme/app", exclude_issue_id="issue-1")]
        )

    async def test_advance_starts_head_of_issue_repo(self) -> None:
        fake = FakeActivities(heads=[pending("issue-9")], starts=[True])
        result = await self.run_wf(fake, AdvanceRepoQueueWorkflow.run, "issue-1")
        self.assertEqual(result, AdvanceResult(started=["plan-issue-issue-9"], skipped=0))
        self.assertEqual(fake.repo_of_inputs, ["issue-1"])
        self.assertEqual(fake.head_requests, [RepoQueueRequest("acme/app")])
        self.assertEqual(fake.started_inputs, ["issue-9"])

    async def test_advance_retries_skipped_head_until_started(self) -> None:
        fake = FakeActivities(heads=[pending("issue-9")], starts=[False, True])
        result = await self.run_wf(fake, AdvanceRepoQueueWorkflow.run, "issue-1")
        self.assertEqual(result, AdvanceResult(started=["plan-issue-issue-9"], skipped=0))
        self.assertEqual(fake.started_inputs, ["issue-9", "issue-9"])
        self.assertEqual(fake.head_requests, [RepoQueueRequest("acme/app")] * 2)

    async def test_advance_gives_up_after_rounds(self) -> None:
        fake = FakeActivities(heads=[pending("issue-9")], starts=[False] * ADVANCE_ROUNDS)
        result = await self.run_wf(fake, AdvanceRepoQueueWorkflow.run, "issue-1")
        self.assertEqual(result, AdvanceResult(started=[], skipped=1))
        self.assertEqual(len(fake.started_inputs), ADVANCE_ROUNDS)

    async def test_advance_busy_repo_does_not_retry(self) -> None:
        fake = FakeActivities(heads=[])
        result = await self.run_wf(fake, AdvanceRepoQueueWorkflow.run, "issue-1")
        self.assertEqual(result, AdvanceResult([], 0))
        self.assertEqual(len(fake.head_requests), 1)

    async def test_advance_unresolvable_repo_advances_all_repos(self) -> None:
        fake = FakeActivities(repo=None, heads=[pending("issue-9")], starts=[False])
        result = await self.run_wf(fake, AdvanceRepoQueueWorkflow.run, "issue-1")
        self.assertEqual(result, AdvanceResult(started=[], skipped=1))
        self.assertEqual(fake.head_requests, [RepoQueueRequest()])
