import asyncio
import unittest
import uuid
from datetime import timedelta

from temporalio import activity
from temporalio.client import Client, WorkflowFailureError
from temporalio.exceptions import ApplicationError, CancelledError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.models import (
    AttachLinkRequest,
    Blocker,
    BranchRequest,
    CloneRepoRequest,
    CommentRequest,
    CommitPlanRequest,
    HumanAnswer,
    MoveIssueRequest,
    PlanIssueInput,
    PlanRequest,
    PlanResult,
    PullInfo,
    RepoResolution,
    RepoTarget,
    UsageReportRequest,
)
from software_factory.orchestration.dependencies import (
    blocked_comment_id,
    render_blocked_comment,
)
from software_factory.orchestration.repo_resolution import repo_problem_comment
from software_factory.orchestration.workflow import PlanIssueWorkflow
from software_factory.providers.base import LimitReason, usage_limit_error
from tests.provider_fakes import ProviderState
from tests.cancellation import cancel_after, heartbeat_until_cancelled

ISSUE = PlanIssueInput(
    issue_id="issue-1",
    identifier="ENG-12",
    title="Adicionar login",
    description=None,
    url=None,
)
TARGET = RepoTarget("acme/app", "pytest")


class FakeActivities(ProviderState):
    def __init__(
        self,
        fail_plan: bool = False,
        fail_commit: bool = False,
        skip_planning_move: bool = False,
        fail_planning_move: bool = False,
        repo_problem: str = "",
        fail_attach: bool = False,
        blockers: list[Blocker] | None = None,
        plan_usage_limit_times: int = 0,
        usage_limit_resets_in: timedelta | None = None,
        still_in_planning: bool = True,
        fail_plan_times: int = 0,
        answers: list[str] | None = None,
        config: tuple[str, str | None, bool] = ("claude", None, False),
        limited: dict[str, timedelta | None] | None = None,
    ) -> None:
        self.init_providers(config, limited)
        # Primeiras execuções de generate_plan que batem o limite de uso.
        self.plan_usage_limit_times = plan_usage_limit_times
        self.usage_limit_resets_in = usage_limit_resets_in
        # Resposta da checagem "ainda em In Planning" (move_issue de In Planning para In Planning).
        self.still_in_planning = still_in_planning
        # Primeiras execuções de generate_plan com falha comum (retentável).
        self.fail_plan_times = fail_plan_times
        # Respostas às perguntas (comentários "precisa de uma decisão"), por signal.
        self.answers = list(answers or [])
        self.client: Client | None = None
        self.blockers = blockers or []
        # Estado de factory/<ID> no GitHub, para a retomada.
        self.open_pull: PullInfo | None = None
        self.merged_pull_url = ""
        self.has_plan = False
        self.branch_requests: list[BranchRequest] = []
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

    @activity.defn(name="resolve_repo")
    async def resolve_repo(self, issue: PlanIssueInput) -> RepoResolution:
        self.calls.append("resolve_repo")
        if self.repo_problem:
            return RepoResolution(problem=self.repo_problem)
        return RepoResolution(target=TARGET)

    @activity.defn(name="pull_request_info")
    async def pull_request_info(self, request: BranchRequest) -> PullInfo | None:
        self.calls.append("pull_request_info")
        self.branch_requests.append(request)
        return self.open_pull

    @activity.defn(name="merged_pull")
    async def merged_pull(self, request: BranchRequest) -> str:
        self.calls.append("merged_pull")
        self.branch_requests.append(request)
        return self.merged_pull_url

    @activity.defn(name="plan_exists")
    async def plan_exists(self, request: BranchRequest) -> bool:
        self.calls.append("plan_exists")
        self.branch_requests.append(request)
        return self.has_plan

    @property
    def sandboxes_created(self) -> int:
        return self.calls.count("create_sandbox")

    @activity.defn(name="post_comment")
    async def post_comment(self, request: CommentRequest) -> str:
        self.calls.append("post_comment")
        self.comments.append(request)
        if self.answers and "precisa de uma decisão" in request.body:
            assert self.client is not None
            handle = self.client.get_workflow_handle(activity.info().workflow_id)
            await handle.signal(
                PlanIssueWorkflow.human_answer,
                HumanAnswer(request.comment_id, "reply-1", self.answers.pop(0)),
            )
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
        if request.to_state == request.from_state == "In Planning":
            return self.still_in_planning
        if request.to_state == "In Planning":
            if self.fail_planning_move:
                raise ApplicationError("status não existe", non_retryable=True)
            if self.skip_planning_move:
                return False
        return True

    @activity.defn(name="create_sandbox")
    async def create_sandbox(self, issue_id: str) -> str:
        self.calls.append("create_sandbox")
        self.check_eligible()
        return "sbx-1"

    @activity.defn(name="clone_repo")
    async def clone_repo(self, request: CloneRepoRequest) -> None:
        self.calls.append("clone_repo")
        self.clone_requests.append(request)

    @activity.defn(name="generate_plan")
    async def generate_plan(self, request: PlanRequest) -> str:
        self.calls.append("generate_plan")
        provider = self.start_session()
        if self.plan_usage_limit_times > 0:
            self.plan_usage_limit_times -= 1
            raise self.hit_limit(provider, self.usage_limit_resets_in)
        if self.fail_plan_times > 0:
            self.fail_plan_times -= 1
            raise RuntimeError("claude falhou uma vez")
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


def activities(fake: FakeActivities) -> list:
    return [
        fake.unfinished_blockers,
        fake.resolve_repo,
        fake.pull_request_info,
        fake.merged_pull,
        fake.plan_exists,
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
        fake.provider_availability,
    ]


class TestPlanIssueWorkflow(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, fake: FakeActivities) -> PlanResult:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            fake.client = env.client
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[PlanIssueWorkflow],
                activities=activities(fake),
            ):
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
                "pull_request_info",
                "merged_pull",
                "plan_exists",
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
                # Só sai de In Planning: issue cancelada no meio não volta para In Progress.
                MoveIssueRequest("issue-1", to_state="In Progress", from_state="In Planning"),
            ],
        )

    def notices(self, fake: FakeActivities) -> list[CommentRequest]:
        return [c for c in fake.comments if "limite de uso atingido" in c.body]

    async def test_plan_usage_limit_waits_and_resumes(self) -> None:
        fake = FakeActivities(plan_usage_limit_times=1, usage_limit_resets_in=timedelta(hours=2))
        result = await self.run_workflow(fake)
        self.assertEqual(result.branch, "factory/ENG-12")
        self.assertFalse(result.stopped)
        self.assertEqual(fake.sandboxes_created, 2)
        self.assertEqual(fake.calls.count("kill_sandbox"), 2)
        notices = self.notices(fake)
        self.assertEqual(len(notices), 1)
        self.assertIn("sessão de planejamento", notices[0].body)
        self.assertIn("Para parar, mova a issue para fora de In Planning", notices[0].body)
        self.assertEqual(fake.moves[-1].to_state, "In Progress")
        self.assertEqual(fake.calls.count("commit_plan"), 1)

    async def test_plan_failover_on_create_sandbox_limit(self) -> None:
        fake = FakeActivities(
            config=("claude", "codex", True),
            limited={"claude": timedelta(hours=5), "codex": timedelta(hours=1)},
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.branch, "factory/ENG-12")
        self.assertFalse(result.stopped)
        self.assertEqual(fake.providers_used, ["codex"])
        self.assertEqual(fake.calls.count("create_sandbox"), 2)
        (notice,) = self.notices(fake)
        self.assertIn("sessão de planejamento", notice.body)

    async def test_plan_generic_failure_still_retries_once(self) -> None:
        fake = FakeActivities(fail_plan_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.branch, "factory/ENG-12")
        self.assertEqual(fake.calls.count("generate_plan"), 2)
        self.assertEqual(fake.sandboxes_created, 1)

    async def test_stops_when_issue_leaves_planning_during_wait(self) -> None:
        fake = FakeActivities(
            plan_usage_limit_times=1,
            usage_limit_resets_in=timedelta(hours=5),
            still_in_planning=False,
        )
        result = await self.run_workflow(fake)
        self.assertTrue(result.stopped)
        self.assertEqual(result.branch, "")
        self.assertNotIn("In Progress", [m.to_state for m in fake.moves])
        self.assertEqual(fake.sandboxes_created, 1)
        self.assertNotIn("commit_plan", fake.calls)
        self.assertIn("token_usage_report:final=False", fake.calls)

    async def test_plan_asks_after_max_usage_limit_waits_and_answer_resumes(self) -> None:
        fake = FakeActivities(
            plan_usage_limit_times=4,
            usage_limit_resets_in=timedelta(hours=1),
            answers=["pode seguir"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.branch, "factory/ENG-12")
        # A resposta não tira o limite: a próxima tentativa (create_sandbox) pausa até o reset.
        self.assertEqual(len(self.notices(fake)), 4)
        self.assertTrue(any("interrompida 4 vezes seguidas" in c.body for c in fake.comments))
        self.assertEqual(fake.calls.count("generate_plan"), 5)

    async def test_plan_not_moved_fails_at_usage_limit_ceiling(self) -> None:
        fake = FakeActivities(
            skip_planning_move=True,
            plan_usage_limit_times=4,
            usage_limit_resets_in=timedelta(hours=1),
        )
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        # Nenhuma checagem de status: a issue não está na etapa.
        self.assertFalse(
            any(m.from_state == m.to_state == "In Planning" for m in fake.moves)
        )
        self.assertEqual(len(self.notices(fake)), 3)
        self.assertNotIn("Para parar", self.notices(fake)[0].body)
        self.assertFalse(any("precisa de uma decisão" in c.body for c in fake.comments))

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
        self.assertIn("commit_plan", fake.calls)
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")
        # Sem saber o status inicial, o move final segue sem guarda.
        self.assertEqual(fake.moves[-1], MoveIssueRequest("issue-1", to_state="In Progress"))

    async def test_open_pull_resumes_in_review_without_planning(self) -> None:
        fake = FakeActivities()
        fake.open_pull = PullInfo(1, "https://github.com/acme/app/pull/1", "h", "main", "b")
        fake.has_plan = True
        result = await self.run_workflow(fake)
        self.assertEqual(result, PlanResult(identifier="ENG-12", resumed="In Review"))
        self.assertEqual(
            fake.calls,
            [
                "unfinished_blockers",
                "resolve_repo",
                "pull_request_info",
                "move_issue:In Review",
                "post_comment",
            ],
        )
        self.assertEqual(
            fake.moves, [MoveIssueRequest("issue-1", to_state="In Review", from_state="To Do")]
        )
        self.assertEqual(fake.branch_requests, [BranchRequest("ENG-12", TARGET)])
        self.assertIn("retomou ENG-12 na review", fake.comments[0].body)

    async def test_plan_resumes_in_progress_without_planning(self) -> None:
        fake = FakeActivities()
        fake.has_plan = True
        result = await self.run_workflow(fake)
        self.assertEqual(result, PlanResult(identifier="ENG-12", resumed="In Progress"))
        self.assertEqual(
            fake.calls,
            [
                "unfinished_blockers",
                "resolve_repo",
                "pull_request_info",
                "merged_pull",
                "plan_exists",
                "move_issue:In Progress",
                "post_comment",
            ],
        )
        self.assertEqual(
            fake.moves,
            [MoveIssueRequest("issue-1", to_state="In Progress", from_state="To Do")],
        )
        self.assertIn("retomou ENG-12 na implementação", fake.comments[0].body)

    async def test_resume_outside_todo_does_not_move_or_comment(self) -> None:
        fake = FakeActivities()
        fake.has_plan = True

        @activity.defn(name="move_issue")
        async def move_issue(request: MoveIssueRequest) -> bool:
            fake.calls.append(f"move_issue:{request.to_state}")
            return False

        fake.move_issue = move_issue  # type: ignore[method-assign]
        result = await self.run_workflow(fake)
        self.assertEqual(result.resumed, "In Progress")
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")
        self.assertEqual(fake.comments, [])

    async def test_merged_pull_only_comments(self) -> None:
        fake = FakeActivities()
        fake.merged_pull_url = "https://github.com/acme/app/pull/9"
        fake.has_plan = True
        result = await self.run_workflow(fake)
        self.assertEqual(
            result,
            PlanResult(identifier="ENG-12", delivered="https://github.com/acme/app/pull/9"),
        )
        self.assertEqual(
            fake.calls,
            [
                "unfinished_blockers",
                "resolve_repo",
                "pull_request_info",
                "merged_pull",
                "post_comment",
            ],
        )
        self.assertEqual(fake.moves, [])
        self.assertIn("já foi entregue", fake.comments[0].body)
        self.assertIn("pull/9", fake.comments[0].body)

    async def test_blocked_issue_does_not_resume(self) -> None:
        fake = FakeActivities(blockers=[Blocker("ENG-1", "Base", "In Progress", None)])
        fake.has_plan = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.blocked, ("ENG-1",))
        self.assertNotIn("plan_exists", fake.calls)

    async def test_planning_move_failure_creates_no_sandbox(self) -> None:
        fake = FakeActivities(fail_planning_move=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(
            fake.calls,
            [
                "unfinished_blockers",
                "resolve_repo",
                "pull_request_info",
                "merged_pull",
                "plan_exists",
                "move_issue:In Planning",
            ],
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


    async def cancel_workflow(
        self, fake: FakeActivities, started: asyncio.Event
    ) -> WorkflowFailureError:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[PlanIssueWorkflow],
                activities=activities(fake),
            ):
                return await cancel_after(
                    env.client,
                    PlanIssueWorkflow.run,
                    ISSUE,
                    f"plan-issue-{uuid.uuid4()}",
                    task_queue,
                    started,
                )

    async def test_cancel_during_plan_kills_sandbox(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="generate_plan")
            async def generate_plan(self, request: PlanRequest) -> str:
                self.calls.append("generate_plan")
                await heartbeat_until_cancelled(started)
                return "plano"

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.calls[-2:], ["generate_plan", "kill_sandbox"])
        self.assertNotIn("commit_plan", fake.calls)
        self.assertNotIn("attach_link", fake.calls)
        self.assertNotIn("move_issue:In Progress", fake.calls)

    async def test_cancel_during_token_report_propagates(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="token_usage_report")
            async def token_usage_report(self, request: UsageReportRequest) -> str:
                self.calls.append("token_usage_report")
                await heartbeat_until_cancelled(started)
                return "relatório"

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.calls[-1], "token_usage_report")
        self.assertNotIn("move_issue:In Progress", fake.calls)


    async def test_cancel_during_attach_link_propagates(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="attach_link")
            async def attach_link(self, request: AttachLinkRequest) -> None:
                self.calls.append("attach_link")
                await heartbeat_until_cancelled(started)

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.calls[-1], "attach_link")
        self.assertNotIn("token_usage_report:final=False", fake.calls)
        self.assertNotIn("move_issue:In Progress", fake.calls)


class TestRepoProblemComment(unittest.TestCase):
    def test_names_problem_and_how_to_fix(self) -> None:
        body = repo_problem_comment("o projeto App não tem link")
        self.assertTrue(body.startswith("**software-factory não sabe em qual repo trabalhar.**"))
        self.assertIn("\n\no projeto App não tem link\n\n", body)
        self.assertIn("`.factory.toml` na branch default do repo", body)
        self.assertIn("dispare a etapa de novo", body)


if __name__ == "__main__":
    unittest.main()
