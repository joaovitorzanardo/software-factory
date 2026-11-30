import asyncio
import unittest
import uuid
from unittest import mock

from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.models import (
    AttachLinkRequest,
    Blocker,
    CloneRepoRequest,
    CommentRequest,
    CommitPlanRequest,
    MoveIssueRequest,
    PlanIssueInput,
    PlanRequest,
    PlanResult,
    RepoHolders,
    RepoQueueRequest,
    RepoResolution,
    RepoTarget,
    UsageReportRequest,
)
from software_factory.orchestration.dependencies import (
    blocked_comment_id,
    render_blocked_comment,
)
from software_factory.orchestration import queue_workflow
from software_factory.orchestration.queue_workflow import ClaimRepoWorkflow
from software_factory.orchestration.repo_queue import queued_comment_id, render_queued_comment
from software_factory.orchestration.repo_resolution import repo_problem_comment
from software_factory.orchestration.workflow import PlanIssueWorkflow

ISSUE = PlanIssueInput(
    issue_id="issue-1",
    identifier="ENG-12",
    title="Adicionar login",
    description=None,
    url=None,
)
TARGET = RepoTarget("acme/app", "pytest")


class FakeActivities:
    def __init__(
        self,
        fail_plan: bool = False,
        fail_commit: bool = False,
        skip_planning_move: bool = False,
        fail_planning_move: bool = False,
        repo_problem: str = "",
        fail_attach: bool = False,
        blockers: list[Blocker] | None = None,
        holders: list[Blocker] | None = None,
        issue_state: str | None = "To Do",
    ) -> None:
        self.blockers = blockers or []
        self.holders = holders or []
        self.issue_state = issue_state
        self.holder_requests: list[RepoQueueRequest] = []
        self.upserts: list[CommentRequest] = []
        self.fail_attach = fail_attach
        self.attachments: list[AttachLinkRequest] = []
        self.repo_problem = repo_problem
        self.fail_plan = fail_plan
        self.fail_commit = fail_commit
        self.skip_planning_move = skip_planning_move
        self.fail_planning_move = fail_planning_move
        self.calls: list[str] = []
        self.moves: list[MoveIssueRequest] = []
        self.clone_requests: list[CloneRepoRequest] = []
        self.commit_requests: list[CommitPlanRequest] = []
        self.comments: list[CommentRequest] = []

    @activity.defn(name="unfinished_blockers")
    async def unfinished_blockers(self, issue_id: str) -> list[Blocker]:
        self.calls.append("unfinished_blockers")
        return self.blockers

    @activity.defn(name="list_repo_holders")
    async def list_repo_holders(self, request: RepoQueueRequest) -> RepoHolders:
        self.calls.append("list_repo_holders")
        self.holder_requests.append(request)
        return RepoHolders(holders=tuple(self.holders), issue_state=self.issue_state)

    @activity.defn(name="resolve_repo")
    async def resolve_repo(self, issue: PlanIssueInput) -> RepoResolution:
        self.calls.append("resolve_repo")
        if self.repo_problem:
            return RepoResolution(problem=self.repo_problem)
        return RepoResolution(target=TARGET)

    @activity.defn(name="post_comment")
    async def post_comment(self, request: CommentRequest) -> str:
        self.calls.append("post_comment")
        self.comments.append(request)
        return request.comment_id

    @activity.defn(name="attach_link")
    async def attach_link(self, request: AttachLinkRequest) -> None:
        self.calls.append("attach_link")
        self.attachments.append(request)
        if self.fail_attach:
            raise ApplicationError("issue não encontrada", non_retryable=True)

    @activity.defn(name="move_issue")
    async def move_issue(self, request: MoveIssueRequest) -> bool:
        self.calls.append(f"move_issue:{request.to_state}")
        self.moves.append(request)
        if request.to_state == "In Planning":
            if self.fail_planning_move:
                raise ApplicationError("status não existe", non_retryable=True)
            if self.skip_planning_move:
                return False
        return True

    @activity.defn(name="create_sandbox")
    async def create_sandbox(self, issue_id: str) -> str:
        self.calls.append("create_sandbox")
        return "sbx-1"

    @activity.defn(name="clone_repo")
    async def clone_repo(self, request: CloneRepoRequest) -> None:
        self.calls.append("clone_repo")
        self.clone_requests.append(request)

    @activity.defn(name="generate_plan")
    async def generate_plan(self, request: PlanRequest) -> str:
        self.calls.append("generate_plan")
        if self.fail_plan:
            raise RuntimeError("claude falhou")
        return f"plano para {request.issue.identifier} em {request.sandbox_id}"

    @activity.defn(name="commit_plan")
    async def commit_plan(self, request: CommitPlanRequest) -> str:
        self.calls.append("commit_plan")
        self.commit_requests.append(request)
        if self.fail_commit:
            raise RuntimeError("push falhou")
        return f"factory/{request.identifier}"

    @activity.defn(name="kill_sandbox")
    async def kill_sandbox(self, sandbox_id: str) -> None:
        self.calls.append("kill_sandbox")

    @activity.defn(name="token_usage_report")
    async def token_usage_report(self, request: UsageReportRequest) -> str:
        self.calls.append(f"token_usage_report:final={request.final}")
        return "relatório"

    @activity.defn(name="upsert_comment")
    async def upsert_comment(self, request: CommentRequest) -> str:
        self.calls.append("upsert_comment")
        self.upserts.append(request)
        return request.comment_id


def worker_for(env: WorkflowEnvironment, task_queue: str, fake: FakeActivities) -> Worker:
    return Worker(
        env.client,
        task_queue=task_queue,
        workflows=[PlanIssueWorkflow, ClaimRepoWorkflow],
        activities=[
            fake.unfinished_blockers,
            fake.list_repo_holders,
            fake.resolve_repo,
            fake.post_comment,
            fake.move_issue,
            fake.attach_link,
            fake.create_sandbox,
            fake.clone_repo,
            fake.generate_plan,
            fake.commit_plan,
            fake.kill_sandbox,
            fake.token_usage_report,
            fake.upsert_comment,
        ],
    )


class TestPlanIssueWorkflow(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, fake: FakeActivities) -> PlanResult:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with worker_for(env, task_queue, fake):
                return await env.client.execute_workflow(
                    PlanIssueWorkflow.run,
                    ISSUE,
                    id=f"plan-issue-{uuid.uuid4()}",
                    task_queue=task_queue,
                )

    async def test_happy_path(self) -> None:
        fake = FakeActivities()
        result = await self.run_workflow(fake)
        self.assertEqual(
            result,
            PlanResult(
                identifier="ENG-12",
                plan="plano para ENG-12 em sbx-1",
                sandbox_id="sbx-1",
                branch="factory/ENG-12",
            ),
        )
        self.assertEqual(
            fake.calls,
            [
                "unfinished_blockers",
                "resolve_repo",
                "list_repo_holders",
                "move_issue:In Planning",
                "create_sandbox",
                "clone_repo",
                "generate_plan",
                "commit_plan",
                "kill_sandbox",
                "attach_link",
                "token_usage_report:final=False",
                "upsert_comment",
                "move_issue:In Progress",
            ],
        )
        self.assertEqual(
            fake.moves,
            [
                MoveIssueRequest(
                    "issue-1",
                    to_state="In Planning",
                    from_state="To Do",
                    require_states=("In Progress",),
                ),
                MoveIssueRequest("issue-1", to_state="In Progress"),
            ],
        )

    async def test_publishes_token_usage_before_in_progress(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(
            fake.calls[-6:],
            [
                "commit_plan",
                "kill_sandbox",
                "attach_link",
                "token_usage_report:final=False",
                "upsert_comment",
                "move_issue:In Progress",
            ],
        )

    async def test_plans_even_when_planning_move_is_skipped(self) -> None:
        fake = FakeActivities(skip_planning_move=True)
        await self.run_workflow(fake)
        self.assertEqual(
            fake.calls[:4],
            ["unfinished_blockers", "resolve_repo", "list_repo_holders", "move_issue:In Planning"],
        )
        self.assertIn("commit_plan", fake.calls)
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")

    async def test_planning_move_failure_creates_no_sandbox(self) -> None:
        # O move para In Planning roda no claim (filho); a falha dele falha o planejamento.
        fake = FakeActivities(fail_planning_move=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(
            fake.calls,
            ["unfinished_blockers", "resolve_repo", "list_repo_holders", "move_issue:In Planning"],
        )

    async def test_kills_sandbox_on_failure(self) -> None:
        fake = FakeActivities(fail_plan=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(fake.calls[-1], "kill_sandbox")
        self.assertIn("generate_plan", fake.calls)
        self.assertNotIn("move_issue:In Progress", fake.calls)

    async def test_kills_sandbox_on_commit_failure(self) -> None:
        fake = FakeActivities(fail_commit=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(fake.calls[-1], "kill_sandbox")
        self.assertIn("commit_plan", fake.calls)
        self.assertNotIn("move_issue:In Progress", fake.calls)

    async def test_happy_path_passes_target(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(fake.calls[:2], ["unfinished_blockers", "resolve_repo"])
        self.assertEqual(fake.clone_requests, [CloneRepoRequest("sbx-1", TARGET)])
        self.assertEqual(fake.commit_requests[0].target, TARGET)

    async def test_pins_repo_after_commit(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(
            fake.attachments,
            [
                AttachLinkRequest(
                    "issue-1",
                    "https://github.com/acme/app/tree/factory/ENG-12",
                    "factory/ENG-12",
                    "acme/app",
                )
            ],
        )
        self.assertLess(fake.calls.index("kill_sandbox"), fake.calls.index("attach_link"))
        self.assertLess(
            fake.calls.index("attach_link"), fake.calls.index("token_usage_report:final=False")
        )

    async def test_pin_failure_still_moves_to_in_progress(self) -> None:
        fake = FakeActivities(fail_attach=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result.branch, "factory/ENG-12")
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")

    async def test_repo_problem_comments_and_fails(self) -> None:
        fake = FakeActivities(repo_problem="o projeto App não tem link para um repo do GitHub")
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        # Nem move_issue, nem sandbox.
        self.assertEqual(fake.calls, ["unfinished_blockers", "resolve_repo", "post_comment"])
        self.assertEqual(fake.comments[0].issue_id, "issue-1")
        self.assertIn("o projeto App não tem link", fake.comments[0].body)

    async def test_blocked_stays_put_and_comments(self) -> None:
        blocker = Blocker("ENG-1", "Login", "In Progress", None)
        fake = FakeActivities(blockers=[blocker])
        result = await self.run_workflow(fake)
        self.assertEqual(result, PlanResult(identifier="ENG-12", blocked=("ENG-1",)))
        self.assertEqual(fake.calls, ["unfinished_blockers", "upsert_comment"])
        self.assertEqual(fake.moves, [])
        self.assertEqual(fake.upserts[0].comment_id, blocked_comment_id("issue-1"))
        self.assertEqual(fake.upserts[0].body, render_blocked_comment([blocker]))

    async def test_blocked_does_not_resolve_repo(self) -> None:
        fake = FakeActivities(
            blockers=[Blocker("ENG-1", "Login", "Todo", None)], repo_problem="sem projeto"
        )
        await self.run_workflow(fake)
        self.assertNotIn("resolve_repo", fake.calls)
        self.assertEqual(fake.comments, [])

    async def test_busy_repo_queues_and_comments(self) -> None:
        holder = Blocker("PER-1", "Login", "In Progress", "https://l/1")
        fake = FakeActivities(holders=[holder])
        result = await self.run_workflow(fake)
        self.assertEqual(result, PlanResult(identifier="ENG-12", queued_behind=("PER-1",)))
        self.assertEqual(
            fake.calls,
            ["unfinished_blockers", "resolve_repo", "list_repo_holders", "upsert_comment"],
        )
        self.assertEqual(fake.holder_requests, [RepoQueueRequest("acme/app", "issue-1")])
        self.assertEqual(fake.moves, [])
        self.assertEqual(
            fake.upserts,
            [
                CommentRequest(
                    "issue-1",
                    queued_comment_id("issue-1"),
                    render_queued_comment("acme/app", [holder]),
                )
            ],
        )

    async def test_busy_repo_requeues_issue_in_holding_state(self) -> None:
        holder = Blocker("PER-1", "Login", "In Progress", "https://l/1")
        fake = FakeActivities(holders=[holder], issue_state="In Progress")
        result = await self.run_workflow(fake)
        self.assertEqual(result, PlanResult(identifier="ENG-12", queued_behind=("PER-1",)))
        self.assertEqual(
            fake.calls,
            [
                "unfinished_blockers",
                "resolve_repo",
                "list_repo_holders",
                "move_issue:To Do",
                "upsert_comment",
            ],
        )
        self.assertEqual(
            fake.moves, [MoveIssueRequest("issue-1", to_state="To Do", from_state="In Progress")]
        )
        self.assertEqual(
            fake.upserts[0].body, render_queued_comment("acme/app", [holder], requeued=True)
        )

    async def test_free_repo_moves_via_claim(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(fake.holder_requests, [RepoQueueRequest("acme/app", "issue-1")])
        self.assertEqual(
            fake.moves[0],
            MoveIssueRequest(
                "issue-1",
                to_state="In Planning",
                from_state="To Do",
                require_states=("In Progress",),
            ),
        )
        self.assertLess(
            fake.calls.index("list_repo_holders"), fake.calls.index("move_issue:In Planning")
        )

    async def test_blocked_does_not_claim(self) -> None:
        fake = FakeActivities(blockers=[Blocker("ENG-1", "Login", "Todo", None)])
        await self.run_workflow(fake)
        self.assertNotIn("list_repo_holders", fake.calls)

    async def test_repo_problem_does_not_claim(self) -> None:
        fake = FakeActivities(repo_problem="sem projeto")
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertNotIn("list_repo_holders", fake.calls)

    async def test_second_claim_waits_for_first(self) -> None:
        holder = Blocker("ENG-12", "Adicionar login", "In Planning", None)
        fake = SerializedClaimFake(holder)
        other = PlanIssueInput("issue-2", "ENG-13", "Logout", None, None)
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with worker_for(env, task_queue, fake):
                first = await env.client.start_workflow(
                    PlanIssueWorkflow.run,
                    ISSUE,
                    id=f"plan-issue-{uuid.uuid4()}",
                    task_queue=task_queue,
                )
                # O claim do primeiro está parado dentro de list_repo_holders.
                await asyncio.wait_for(fake.first_entered.wait(), 30)
                second = await env.client.start_workflow(
                    PlanIssueWorkflow.run,
                    other,
                    id=f"plan-issue-{uuid.uuid4()}",
                    task_queue=task_queue,
                )
                # O segundo tentou abrir o claim-repo-acme/app e colidiu com o claim rodando.
                await asyncio.wait_for(child_start_collided(second), 30)
                self.assertEqual(fake.holder_requests, [RepoQueueRequest("acme/app", "issue-1")])
                fake.release.set()
                first_result = await first.result()
                second_result = await second.result()
        self.assertEqual(first_result.branch, "factory/ENG-12")
        self.assertEqual(second_result, PlanResult(identifier="ENG-13", queued_behind=("ENG-12",)))
        self.assertEqual(
            fake.holder_requests,
            [RepoQueueRequest("acme/app", "issue-1"), RepoQueueRequest("acme/app", "issue-2")],
        )
        planning_moves = [m for m in fake.moves if m.to_state == "In Planning"]
        self.assertEqual([m.issue_id for m in planning_moves], ["issue-1"])
        self.assertNotIn("issue-2", [m.issue_id for m in fake.moves])

    async def test_claim_busy_for_all_attempts_fails_without_retry(self) -> None:
        fake = SerializedClaimFake(Blocker("ENG-12", "Adicionar login", "In Planning", None))
        other = PlanIssueInput("issue-2", "ENG-13", "Logout", None, None)
        task_queue = f"test-{uuid.uuid4()}"
        with mock.patch.object(queue_workflow, "CLAIM_ATTEMPTS", 2):
            async with await WorkflowEnvironment.start_time_skipping() as env:
                async with worker_for(env, task_queue, fake):
                    first = await env.client.start_workflow(
                        PlanIssueWorkflow.run,
                        ISSUE,
                        id=f"plan-issue-{uuid.uuid4()}",
                        task_queue=task_queue,
                    )
                    await asyncio.wait_for(fake.first_entered.wait(), 30)
                    second = await env.client.start_workflow(
                        PlanIssueWorkflow.run,
                        other,
                        id=f"plan-issue-{uuid.uuid4()}",
                        task_queue=task_queue,
                    )
                    try:
                        with self.assertRaises(WorkflowFailureError) as raised:
                            await asyncio.wait_for(second.result(), 60)
                    finally:
                        fake.release.set()
                    await first.result()
        cause = raised.exception.cause
        self.assertIsInstance(cause, ApplicationError)
        self.assertTrue(cause.non_retryable)
        self.assertIn("2 tentativas", str(cause))
        self.assertNotIn("issue-2", [m.issue_id for m in fake.moves])


class SerializedClaimFake(FakeActivities):
    """Segura a primeira chamada de list_repo_holders até `release`; as seguintes veem `holder`."""

    def __init__(self, holder: Blocker) -> None:
        super().__init__()
        self.holder = holder
        self.first_entered = asyncio.Event()
        self.release = asyncio.Event()

    @activity.defn(name="list_repo_holders")
    async def list_repo_holders(self, request: RepoQueueRequest) -> RepoHolders:
        self.calls.append("list_repo_holders")
        self.holder_requests.append(request)
        if len(self.holder_requests) == 1:
            self.first_entered.set()
            await self.release.wait()
            return RepoHolders(issue_state="To Do")
        return RepoHolders(holders=(self.holder,), issue_state="To Do")


async def child_start_collided(handle) -> None:
    """Espera um StartChildWorkflowExecutionFailed (id já em uso) no histórico do workflow."""
    while True:
        history = await handle.fetch_history()
        if any(
            event.HasField("start_child_workflow_execution_failed_event_attributes")
            for event in history.events
        ):
            return
        await asyncio.sleep(0.1)


class TestRepoProblemComment(unittest.TestCase):
    def test_names_problem_and_how_to_fix(self) -> None:
        body = repo_problem_comment("o projeto App não tem link")
        self.assertTrue(body.startswith("**software-factory não sabe em qual repo trabalhar.**"))
        self.assertIn("\n\no projeto App não tem link\n\n", body)
        self.assertIn("`.factory.toml` na branch default do repo", body)
        self.assertIn("dispare a etapa de novo", body)


if __name__ == "__main__":
    unittest.main()
