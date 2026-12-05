import asyncio
import unittest
import uuid
from datetime import timedelta

from temporalio import activity
from temporalio.client import Client, WorkflowFailureError
from temporalio.common import TypedSearchAttributes
from temporalio.exceptions import ApplicationError, CancelledError
from temporalio.worker import Worker

from software_factory.orchestration import issue_state
from software_factory.orchestration.models import (
    ExecutionEvent,
    AttachLinkRequest,
    Blocker,
    BlocksRelationRequest,
    BranchRequest,
    CloneRepoRequest,
    CommentRequest,
    CommitPlanRequest,
    HumanAnswer,
    IssueRecordRequest,
    MoveIssueRequest,
    PlanIssueInput,
    PlanRequest,
    PlanResult,
    PullInfo,
    RepoResolution,
    RepoTarget,
    SplitLimits,
    SubIssue,
    SubIssueRequest,
    UsageReportRequest,
)
from software_factory.orchestration.plan_split import sub_issue_id
from software_factory.orchestration.repos import pin_url
from software_factory.orchestration.dependencies import (
    blocked_comment_id,
    render_blocked_comment,
)
from software_factory.orchestration.repo_resolution import repo_problem_comment
from software_factory.orchestration.workflow import PlanIssueWorkflow
from software_factory.providers.base import LimitReason, usage_limit_error
from tests.provider_fakes import ProviderState
from tests.temporal_env import SharedTemporalTestCase
from tests.cancellation import cancel_after, heartbeat_until_cancelled

ISSUE = PlanIssueInput(
    issue_id="issue-1",
    identifier="ENG-12",
    title="Adicionar login",
    description=None,
    url=None,
)
TARGET = RepoTarget("acme/app", "pytest")
BIG_TARGET = RepoTarget("acme/app", "pytest", split_limits=SplitLimits(2, 0))
BIG_PLAN = """# Plano

### Task 1: Modelo

- Create: `a.py`

### Task 2: API

- Create: `b.py`

### Task 3: Tela

- Create: `c.py`

### Task 4: Docs

- Modify: `README.md`

## Divisão proposta

### Parte 1: Modelo e API
Tarefas: 1, 2
Backend.

### Parte 2: Tela e docs
Tarefas: 3, 4
Frontend.
"""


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
        plan_text: str | None = None,
        target: RepoTarget = TARGET,
        fail_sub_issue_times: int = 0,
    ) -> None:
        self.init_providers(config, limited)
        # Texto que generate_plan devolve; None = "plano para <ID> em <sandbox>".
        self.plan_text = plan_text
        self.target = target
        self.plan_requests: list[PlanRequest] = []
        self.sub_issue_requests: list[SubIssueRequest] = []
        self.blocks: list[BlocksRelationRequest] = []
        # Primeiras chamadas de create_sub_issue que falham sem retry (ex.: time sem Backlog).
        self.fail_sub_issue_times = fail_sub_issue_times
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
        # Eventos da execução (PER-18), fora de `calls`: não mudam as sequências.
        self.events: list[ExecutionEvent] = []
        self.fail_record_event = False
        # Metadados (PER-26), fora de `calls` pelo mesmo motivo.
        self.metadata: list = []
        self.fail_record_metadata = False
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
        return RepoResolution(target=self.target)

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
        self.plan_requests.append(request)
        provider = self.start_session()
        if self.plan_usage_limit_times > 0:
            self.plan_usage_limit_times -= 1
            raise self.hit_limit(provider, self.usage_limit_resets_in)
        if self.fail_plan_times > 0:
            self.fail_plan_times -= 1
            raise RuntimeError("claude falhou uma vez")
        if self.fail_plan:
            raise RuntimeError("claude falhou")
        if self.plan_text is not None:
            return self.plan_text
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

    @activity.defn(name="create_sub_issue")
    async def create_sub_issue(self, request: SubIssueRequest) -> SubIssue:
        self.calls.append("create_sub_issue")
        if self.fail_sub_issue_times > 0:
            self.fail_sub_issue_times -= 1
            raise ApplicationError("time sem status do tipo backlog", non_retryable=True)
        self.sub_issue_requests.append(request)
        n = len(self.sub_issue_requests)
        return SubIssue(
            request.new_issue_id, f"ENG-{12 + n}", f"https://linear.app/x/ENG-{12 + n}", "Backlog"
        )

    @activity.defn(name="create_blocks_relation")
    async def create_blocks_relation(self, request: BlocksRelationRequest) -> None:
        self.calls.append("create_blocks_relation")
        self.blocks.append(request)

    @activity.defn(name="upsert_comment")
    async def upsert_comment(self, request: CommentRequest) -> str:
        self.calls.append("upsert_comment")
        self.upserts.append(request)
        return request.comment_id

    @activity.defn(name="record_event")
    async def record_event(self, event: ExecutionEvent) -> None:
        if self.fail_record_event:
            raise ApplicationError("db travado", non_retryable=True)
        self.events.append(event)

    @activity.defn(name="record_issue")
    async def record_issue(self, request: IssueRecordRequest) -> None:
        if self.fail_record_metadata:
            raise ApplicationError("db travado", non_retryable=True)
        self.metadata.append(request)

    @activity.defn(name="record_pull")
    async def record_pull(self, record: object) -> None:
        if self.fail_record_metadata:
            raise ApplicationError("db travado", non_retryable=True)
        self.metadata.append(record)


def activities(fake: FakeActivities) -> list:
    return [
        fake.record_event,
        fake.record_issue,
        fake.record_pull,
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
        fake.create_sub_issue,
        fake.create_blocks_relation,
    ]


class TestPlanIssueWorkflow(SharedTemporalTestCase):
    async def run_workflow(self, fake: FakeActivities) -> PlanResult:
        task_queue = f"test-{uuid.uuid4()}"
        fake.client = self.client
        async with Worker(
            self.client,
            task_queue=task_queue,
            workflows=[PlanIssueWorkflow],
            activities=activities(fake),
        ):
            self.workflow_id = f"plan-issue-{uuid.uuid4()}"
            return await self.client.execute_workflow(
                PlanIssueWorkflow.run,
                ISSUE,
                id=self.workflow_id,
                task_queue=task_queue,
            )

    async def search_attributes(self) -> TypedSearchAttributes:
        handle = self.client.get_workflow_handle(self.workflow_id)
        return (await handle.describe()).typed_search_attributes

    async def test_publishes_stage_and_planned_outcome(self) -> None:
        await self.run_workflow(FakeActivities())
        attrs = await self.search_attributes()
        self.assertEqual(attrs.get(issue_state.IDENTIFIER), ISSUE.identifier)
        self.assertEqual(attrs.get(issue_state.STAGE), "plan")
        self.assertEqual(attrs.get(issue_state.OUTCOME), "planned")

    async def test_blocked_outcome(self) -> None:
        fake = FakeActivities(blockers=[Blocker("ENG-1", "Login", "In Progress", None)])
        await self.run_workflow(fake)
        self.assertEqual((await self.search_attributes()).get(issue_state.OUTCOME), "blocked")

    async def test_resumed_outcome(self) -> None:
        fake = FakeActivities()
        fake.open_pull = PullInfo(1, "https://github.com/acme/app/pull/1", "h", "main", "b")
        fake.has_plan = True
        await self.run_workflow(fake)
        self.assertEqual((await self.search_attributes()).get(issue_state.OUTCOME), "resumed")

    async def test_failure_outcome(self) -> None:
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(FakeActivities(fail_plan=True))
        attrs = await self.search_attributes()
        self.assertEqual(attrs.get(issue_state.OUTCOME), "failed")
        self.assertIs(attrs.get(issue_state.WAITING), False)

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

    def questions(self, fake: FakeActivities) -> list[CommentRequest]:
        return [c for c in fake.comments if "precisa de uma decisão" in c.body]

    async def test_big_plan_asks_and_does_not_move_to_in_progress(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, answers=["dividir"])
        result = await self.run_workflow(fake)
        self.assertNotIn("move_issue:In Progress", fake.calls)
        (question,) = self.questions(fake)
        self.assertIn("`dividir`", question.body)
        self.assertIn("Modelo e API", question.body)
        self.assertEqual(result.split, ("ENG-13", "ENG-14"))
        self.assertEqual(result.plan, BIG_PLAN)
        self.assertEqual(result.branch, "factory/ENG-12")
        self.assertFalse(result.stopped)

    async def test_split_question_reason(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, answers=["Dividir"])
        await self.run_workflow(fake)
        [question] = [e for e in fake.events if e.kind == "question"]
        self.assertEqual(question.reason, "split")
        [answer] = [e for e in fake.events if e.kind == "answer"]
        self.assertEqual(answer.text, "Dividir")

    async def test_split_question_publishes_waiting_reason(self) -> None:
        waiting: list[TypedSearchAttributes] = []

        class Fake(FakeActivities):
            @activity.defn(name="move_issue")
            async def move_issue(self, request: MoveIssueRequest) -> bool:
                questions = [c for c in self.comments if "precisa de uma decisão" in c.body]
                if questions and not waiting:
                    # Primeiro poll da espera: lê o estado e responde.
                    assert self.client is not None
                    handle = self.client.get_workflow_handle(activity.info().workflow_id)
                    waiting.append((await handle.describe()).typed_search_attributes)
                    await handle.signal(
                        PlanIssueWorkflow.human_answer,
                        HumanAnswer(questions[-1].comment_id, "reply-1", "seguir"),
                    )
                return await super().move_issue(request)

        fake = Fake(plan_text=BIG_PLAN, target=BIG_TARGET)
        await self.run_workflow(fake)
        (attrs,) = waiting
        self.assertIs(attrs.get(issue_state.WAITING), True)
        self.assertEqual(attrs.get(issue_state.WAITING_REASON), "split")
        self.assertEqual(attrs.get(issue_state.ACTIVITY), "generate_plan")
        self.assertIsNone(attrs.get(issue_state.ATTEMPT))
        final = await self.search_attributes()
        self.assertIs(final.get(issue_state.WAITING), False)
        self.assertIsNone(final.get(issue_state.WAITING_REASON))

    async def test_divide_creates_chained_sub_issues_then_moves_to_todo(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, answers=["Dividir"])
        await self.run_workflow(fake)
        after = fake.calls[fake.calls.index("upsert_comment") + 1 :]
        self.assertEqual(
            after,
            [
                "post_comment",
                "create_sub_issue",
                "create_sub_issue",
                "attach_link",
                "attach_link",
                "create_blocks_relation",
                "move_issue:To Do",
                "move_issue:To Do",
                "post_comment",
            ],
        )
        first, second = fake.sub_issue_requests
        self.assertEqual(first.parent_issue_id, "issue-1")
        self.assertEqual(first.new_issue_id, sub_issue_id("issue-1", 1))
        self.assertEqual(second.new_issue_id, sub_issue_id("issue-1", 2))
        self.assertEqual(first.title, "Modelo e API")
        self.assertIn("Parte 1 de 2", first.description)
        self.assertEqual(
            fake.blocks,
            [BlocksRelationRequest(sub_issue_id("issue-1", 1), sub_issue_id("issue-1", 2))],
        )
        todo = [m for m in fake.moves if m.to_state == "To Do"]
        self.assertEqual(
            todo,
            [
                MoveIssueRequest(sub_issue_id("issue-1", 1), to_state="To Do", from_state="Backlog"),
                MoveIssueRequest(sub_issue_id("issue-1", 2), to_state="To Do", from_state="Backlog"),
            ],
        )
        pins = [a for a in fake.attachments if a.issue_id != "issue-1"]
        self.assertEqual(
            [(a.issue_id, a.url, a.title, a.subtitle) for a in pins],
            [
                (sub_issue_id("issue-1", 1), pin_url("acme/app", "ENG-13"), "factory/ENG-13", "acme/app"),
                (sub_issue_id("issue-1", 2), pin_url("acme/app", "ENG-14"), "factory/ENG-14", "acme/app"),
            ],
        )
        done = fake.comments[-1].body
        self.assertIn("[ENG-13](", done)
        self.assertIn("[ENG-14](", done)

    async def test_failed_division_asks_again_and_retries(self) -> None:
        fake = FakeActivities(
            plan_text=BIG_PLAN, target=BIG_TARGET, answers=["dividir", "dividir"], fail_sub_issue_times=1
        )
        result = await self.run_workflow(fake)
        first, second = self.questions(fake)
        self.assertIn("Não consegui criar as sub-issues", second.body)
        self.assertIn("time sem status do tipo backlog", second.body)
        self.assertIn("`dividir`", second.body)
        self.assertEqual(result.split, ("ENG-13", "ENG-14"))
        self.assertNotIn("move_issue:In Progress", fake.calls)

    async def test_proceed_moves_to_in_progress_without_sub_issues(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, answers=["seguir"])
        result = await self.run_workflow(fake)
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")
        self.assertNotIn("create_sub_issue", fake.calls)
        self.assertEqual(result.split, ())
        self.assertEqual(result.plan, BIG_PLAN)

    async def test_unrecognized_answer_asks_again(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, answers=["talvez", "seguir"])
        await self.run_workflow(fake)
        first, second = self.questions(fake)
        self.assertNotIn("Não entendi", first.body)
        self.assertIn("Não entendi a resposta.", second.body)
        self.assertIn("`dividir`", second.body)
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")

    async def test_leaving_planning_while_asking_stops(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, still_in_planning=False)
        result = await self.run_workflow(fake)
        self.assertTrue(result.stopped)
        self.assertEqual(result.plan, BIG_PLAN)
        self.assertNotIn("create_sub_issue", fake.calls)
        self.assertNotIn("move_issue:In Progress", fake.calls)

    async def test_plan_within_limits_does_not_ask(self) -> None:
        target = RepoTarget("acme/app", "pytest", split_limits=SplitLimits(8, 20))
        fake = FakeActivities(plan_text=BIG_PLAN, target=target)
        await self.run_workflow(fake)
        self.assertEqual(self.questions(fake), [])
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")

    async def test_single_part_proceeds_without_asking(self) -> None:
        plan = "### Task 1: Tudo\n\n- Create: `a.py`\n- Create: `b.py`\n- Create: `c.py`\n"
        target = RepoTarget("acme/app", "pytest", split_limits=SplitLimits(0, 2))
        fake = FakeActivities(plan_text=plan, target=target)
        await self.run_workflow(fake)
        self.assertEqual(self.questions(fake), [])
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")

    async def test_not_moved_skips_split_check(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, skip_planning_move=True)
        await self.run_workflow(fake)
        self.assertEqual(self.questions(fake), [])
        self.assertEqual(fake.calls[-1], "move_issue:In Progress")

    async def test_plan_request_carries_split_limits(self) -> None:
        fake = FakeActivities(target=BIG_TARGET)
        await self.run_workflow(fake)
        self.assertEqual(fake.plan_requests[0].split_limits, SplitLimits(2, 0))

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

    async def test_plan_stopped_records_stopped_event(self) -> None:
        fake = FakeActivities(plan_text=BIG_PLAN, target=BIG_TARGET, still_in_planning=False)
        await self.run_workflow(fake)
        self.assertEqual(fake.events[-1].kind, "stopped")
        self.assertEqual(fake.events[-1].level, "INFO")
        self.assertIn("In Planning", fake.events[-1].text)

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

    async def test_plan_failure_records_error_event(self) -> None:
        fake = FakeActivities(fail_plan=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        failure = fake.events[-1]
        self.assertEqual(failure.kind, "failure")
        self.assertEqual(failure.level, "ERROR")
        self.assertEqual(failure.activity, "generate_plan")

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

    async def test_blocked_records_blockers(self) -> None:
        fake = FakeActivities(blockers=[Blocker("ATL-3", "Base", "In Progress", None)])
        await self.run_workflow(fake)
        self.assertEqual(fake.metadata, [IssueRecordRequest("issue-1", blocked_by=("ATL-3",))])

    async def test_records_issue_after_resolve_target(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(
            fake.metadata,
            [IssueRecordRequest("issue-1", target=TARGET, blocked_by=(), started=True)],
        )

    async def test_resume_records_issue(self) -> None:
        fake = FakeActivities()
        fake.open_pull = PullInfo(7, "https://github.com/acme/app/pull/7", "abc", "main", "b")
        result = await self.run_workflow(fake)
        self.assertEqual(result.resumed, "In Review")
        self.assertEqual(
            fake.metadata,
            [IssueRecordRequest("issue-1", target=TARGET, blocked_by=(), started=True)],
        )

    async def test_record_metadata_failure_does_not_break_workflow(self) -> None:
        fake = FakeActivities()
        fake.fail_record_metadata = True
        result = await self.run_workflow(fake)
        self.assertEqual(result, await self.run_workflow(FakeActivities()))

    async def test_blocked_does_not_resolve_repo(self) -> None:
        fake = FakeActivities(
            blockers=[Blocker("ENG-1", "Login", "Todo", None)], repo_problem="sem projeto"
        )
        await self.run_workflow(fake)
        self.assertNotIn("resolve_repo", fake.calls)
        self.assertEqual(fake.comments, [])


    async def cancel_workflow(
        self, fake: FakeActivities, started: asyncio.Event, stop_signal: str | None = None
    ) -> WorkflowFailureError:
        """Cancela depois de `started`; guarda os search attributes finais em `cancel_attrs`."""
        task_queue = f"test-{uuid.uuid4()}"
        workflow_id = f"plan-issue-{uuid.uuid4()}"
        async with self.isolated_client() as client:
            async with Worker(
                client,
                task_queue=task_queue,
                workflows=[PlanIssueWorkflow],
                activities=activities(fake),
            ):
                error = await cancel_after(
                    client, PlanIssueWorkflow.run, ISSUE, workflow_id, task_queue, started, stop_signal
                )
                description = await client.get_workflow_handle(workflow_id).describe()
                self.cancel_attrs = description.typed_search_attributes
                return error

    async def test_pause_during_plan_publishes_paused(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="generate_plan")
            async def generate_plan(self, request: PlanRequest) -> str:
                await heartbeat_until_cancelled(started)
                raise AssertionError("não chega aqui")

        await self.cancel_workflow(Fake(), started, stop_signal="paused")
        self.assertEqual(self.cancel_attrs.get(issue_state.OUTCOME), "paused")
        self.assertIs(self.cancel_attrs.get(issue_state.WAITING), False)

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
