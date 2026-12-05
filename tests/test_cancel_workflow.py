import unittest
import uuid

from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.cancel_workflow import CancelIssueWorkflow
from software_factory.orchestration.models import (
    BranchRequest,
    CancelResult,
    CommentRequest,
    PR_CLOSED,
    ExecutionEvent,
    PlanIssueInput,
    PullRecord,
    RepoResolution,
    RepoTarget,
    RollbackResult,
    UsageReportRequest,
)

ISSUE = PlanIssueInput(
    issue_id="issue-1", identifier="PER-1", title="t", description=None, url=None
)
TARGET = RepoTarget("owner/repo", "pytest")
PULL = "https://github.com/owner/repo/pull/3"


class FakeActivities:
    def __init__(
        self,
        stopped: list[str],
        resolution: RepoResolution,
        rollback: RollbackResult,
        fail_resolve: bool = False,
        fail_rollback: bool = False,
    ):
        self.fail_resolve = fail_resolve
        self.fail_rollback = fail_rollback
        self.stopped = stopped
        self.resolution = resolution
        self.rollback = rollback
        self.calls: list[str] = []
        self.comments: list[CommentRequest] = []
        self.rollbacks: list[BranchRequest] = []
        self.reports: list[UsageReportRequest] = []
        self.events: list[ExecutionEvent] = []
        self.metadata: list = []
        self.fail_record_metadata = False

    @activity.defn(name="stop_issue_workflows")
    async def stop_issue_workflows(self, issue_id: str) -> list[str]:
        self.calls.append("stop")
        return self.stopped

    @activity.defn(name="resolve_repo")
    async def resolve_repo(self, issue: PlanIssueInput) -> RepoResolution:
        self.calls.append("resolve")
        if self.fail_resolve:
            raise ApplicationError("GitHub recusou", non_retryable=True)
        return self.resolution

    @activity.defn(name="rollback_branch")
    async def rollback_branch(self, request: BranchRequest) -> RollbackResult:
        self.calls.append("rollback")
        self.rollbacks.append(request)
        if self.fail_rollback:
            raise ApplicationError("branch protegida", non_retryable=True)
        return self.rollback

    @activity.defn(name="post_comment")
    async def post_comment(self, request: CommentRequest) -> str:
        self.calls.append("post_comment")
        self.comments.append(request)
        return request.comment_id

    @activity.defn(name="token_usage_report")
    async def token_usage_report(self, request: UsageReportRequest) -> str:
        self.calls.append("token_usage_report")
        self.reports.append(request)
        return "tokens"

    @activity.defn(name="record_event")
    async def record_event(self, event: ExecutionEvent) -> None:
        self.events.append(event)

    @activity.defn(name="record_pull")
    async def record_pull(self, record: PullRecord) -> None:
        if self.fail_record_metadata:
            raise ApplicationError("db travado", non_retryable=True)
        self.metadata.append(record)

    @activity.defn(name="record_issue")
    async def record_issue(self, request: object) -> None:
        if self.fail_record_metadata:
            raise ApplicationError("db travado", non_retryable=True)
        self.metadata.append(request)

    @activity.defn(name="upsert_comment")
    async def upsert_comment(self, request: CommentRequest) -> str:
        self.calls.append("upsert_comment")
        return request.comment_id


class TestCancelIssueWorkflow(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, fake: FakeActivities) -> CancelResult:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[CancelIssueWorkflow],
                activities=[
                    fake.stop_issue_workflows,
                    fake.resolve_repo,
                    fake.rollback_branch,
                    fake.post_comment,
                    fake.token_usage_report,
                    fake.upsert_comment,
                    fake.record_event,
                    fake.record_issue,
                    fake.record_pull,
                ],
            ):
                return await env.client.execute_workflow(
                    CancelIssueWorkflow.run,
                    ISSUE,
                    id=f"cancel-issue-{uuid.uuid4()}",
                    task_queue=task_queue,
                )

    async def test_stops_rolls_back_and_comments(self) -> None:
        rollback = RollbackResult(closed_pull=PULL, branch_deleted=True)
        fake = FakeActivities(
            ["implement-issue-issue-1"], RepoResolution(target=TARGET), rollback
        )
        result = await self.run_workflow(fake)
        self.assertEqual(
            result, CancelResult("PER-1", ("implement-issue-issue-1",), rollback, "")
        )
        self.assertEqual(fake.rollbacks, [BranchRequest("PER-1", TARGET)])
        self.assertEqual(len(fake.comments), 1)
        body = fake.comments[0].body
        self.assertIn("- Etapas interrompidas: Implementação", body)
        self.assertNotIn("implement-issue-issue-1", body)
        self.assertIn(f"- PR fechada: {PULL}", body)
        self.assertIn("- Branch `factory/PER-1` apagada.", body)
        self.assertEqual(fake.reports, [UsageReportRequest("issue-1")])
        self.assertLess(fake.calls.index("stop"), fake.calls.index("rollback"))

    async def test_cancel_records_stopped_per_workflow(self) -> None:
        fake = FakeActivities(
            ["implement-issue-x", "review-issue-x"], RepoResolution(target=TARGET), RollbackResult()
        )
        await self.run_workflow(fake)
        self.assertEqual(
            [(e.workflow_id, e.run_id) for e in fake.events],
            [("implement-issue-x", None), ("review-issue-x", None)],
        )
        for event in fake.events:
            self.assertEqual(event.kind, "stopped")
            self.assertEqual(event.level, "INFO")
            self.assertEqual(event.issue_id, "issue-1")
            self.assertEqual(event.text, "Execução cancelada.")

    async def test_closed_pull_records_closed(self) -> None:
        rollback = RollbackResult(closed_pull=PULL, branch_deleted=True)
        fake = FakeActivities(["implement-issue-x"], RepoResolution(target=TARGET), rollback)
        await self.run_workflow(fake)
        self.assertEqual(fake.metadata, [PullRecord("issue-1", PULL, PR_CLOSED)])

    async def test_no_pull_records_nothing(self) -> None:
        rollback = RollbackResult(branch_deleted=True)
        fake = FakeActivities(["implement-issue-x"], RepoResolution(target=TARGET), rollback)
        await self.run_workflow(fake)
        self.assertEqual(fake.metadata, [])

    async def test_record_metadata_failure_does_not_break_cancel(self) -> None:
        rollback = RollbackResult(closed_pull=PULL, branch_deleted=True)
        fake = FakeActivities(["implement-issue-x"], RepoResolution(target=TARGET), rollback)
        fake.fail_record_metadata = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.rollback, rollback)
        self.assertEqual(len(fake.comments), 1)

    async def test_nothing_to_undo_posts_no_comment(self) -> None:
        fake = FakeActivities([], RepoResolution(target=TARGET), RollbackResult())
        result = await self.run_workflow(fake)
        self.assertEqual(result, CancelResult("PER-1", (), RollbackResult(), ""))
        self.assertEqual(fake.comments, [])
        self.assertEqual(fake.reports, [])

    async def test_repo_problem_still_stops_and_reports(self) -> None:
        fake = FakeActivities(
            ["plan-issue-issue-1"], RepoResolution(problem="sem projeto"), RollbackResult()
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.stopped, ("plan-issue-issue-1",))
        self.assertEqual(result.problem, "sem projeto")
        self.assertNotIn("rollback", fake.calls)
        self.assertEqual(len(fake.comments), 1)
        body = fake.comments[0].body
        self.assertIn("Não limpei o repo: sem projeto", body)
        self.assertNotIn("não sabe em qual repo trabalhar", body)
        self.assertEqual(fake.reports, [UsageReportRequest("issue-1")])

    async def test_resolve_failure_after_stop_still_comments_and_reports(self) -> None:
        fake = FakeActivities(
            ["implement-issue-issue-1"],
            RepoResolution(target=TARGET),
            RollbackResult(),
            fail_resolve=True,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.stopped, ("implement-issue-issue-1",))
        self.assertIn("GitHub recusou", result.problem)
        self.assertNotIn("rollback", fake.calls)
        self.assertEqual(len(fake.comments), 1)
        self.assertIn("Não limpei o repo:", fake.comments[0].body)
        self.assertIn("GitHub recusou", fake.comments[0].body)
        self.assertEqual(fake.reports, [UsageReportRequest("issue-1")])

    async def test_rollback_failure_after_stop_still_comments_and_reports(self) -> None:
        fake = FakeActivities(
            ["review-issue-issue-1"],
            RepoResolution(target=TARGET),
            RollbackResult(),
            fail_rollback=True,
        )
        result = await self.run_workflow(fake)
        self.assertIsNone(result.rollback)
        self.assertIn("branch protegida", result.problem)
        self.assertEqual(len(fake.comments), 1)
        self.assertIn("Não limpei o repo:", fake.comments[0].body)
        self.assertIn("branch protegida", fake.comments[0].body)
        self.assertEqual(fake.reports, [UsageReportRequest("issue-1")])
