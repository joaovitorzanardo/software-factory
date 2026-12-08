import asyncio
import unittest
import uuid
from datetime import datetime, timedelta
from unittest import mock

from temporalio import activity
from temporalio.client import Client, WorkflowFailureError, WorkflowHandle
from temporalio.common import TypedSearchAttributes
from temporalio.exceptions import ApplicationError, CancelledError
from temporalio.worker import Worker

from software_factory.orchestration import interruptions, issue_state
from software_factory.orchestration.implement_workflow import ImplementIssueWorkflow
from software_factory.orchestration.interruptions import (
    INTERRUPTION_POLICIES,
    InterruptionPolicy,
    session_interrupted_error,
)
from software_factory.providers.base import LimitReason, usage_limit_error
from software_factory.providers.base import CREDIT_RETRY_INTERVAL
from tests.provider_fakes import ProviderState
from software_factory.orchestration.models import (
    ExecutionEvent,
    OUTCOME_PR_OPENED,
    OUTCOME_STOPPED,
    ConflictResolution,
    ResolveConflictsRequest,
    SyncResult,
    AnalyzeRequest,
    BranchRequest,
    Clarification,
    CloneBranchRequest,
    CommentRequest,
    CommitImplementationRequest,
    Denial,
    FixAnalysis,
    FixRequest,
    HumanAnswer,
    ImplementRequest,
    ImplementResult,
    IssueRecordRequest,
    MoveIssueRequest,
    PlanIssueInput,
    PR_OPEN,
    PullRecord,
    PullRequestRequest,
    RepoResolution,
    RepoTarget,
    RunTestsRequest,
    SessionResult,
    StageBudget,
    StageSpend,
    StageSpendRequest,
    StopSessionRequest,
    TestRunResult,
    UsageReportRequest,
)
from software_factory.orchestration.budget import budget_label
from software_factory.orchestration.sessions import MAX_FIX_ATTEMPTS, STAGNATION_QUESTION
from tests.temporal_env import SharedTemporalTestCase
from tests.cancellation import cancel_after, heartbeat_until_cancelled

ISSUE = PlanIssueInput(
    issue_id="issue-1",
    identifier="ENG-12",
    title="Adicionar login",
    description=None,
    url="https://linear.app/acme/issue/ENG-12",
)
PR_URL = "https://github.com/acme/app/pull/7"
TARGET = RepoTarget("acme/app", "pytest")
BUDGET_TARGET = RepoTarget("acme/app", "pytest", budget=StageBudget(implement_usd=2.0))
# Execução "travada" (sem heartbeat) por mais que o heartbeat timeout de 300 ms dos testes.
HANG_S = 3


async def hang() -> None:
    await asyncio.sleep(HANG_S)


async def workflow_attributes(client: Client | None) -> TypedSearchAttributes:
    """Search attributes da workflow da activity em curso."""
    assert client is not None
    handle = client.get_workflow_handle(activity.info().workflow_id)
    return (await handle.describe()).typed_search_attributes


class FakeActivities(ProviderState):
    def __init__(
        self,
        not_in_progress: bool = False,
        no_plan: bool = False,
        red_runs: int = 0,
        fail_implement: bool = False,
        fail_commit: bool = False,
        analyses: list[FixAnalysis] | None = None,
        answers: list[str] | None = None,
        stop_after_checks: int | None = None,
        wrong_answer_first: str | None = None,
        flaky_check: int | None = None,
        flaky_failures: int = 0,
        fail_fix_times: int = 0,
        fail_analysis_times: int = 0,
        answer_on_poll: str | None = None,
        repo_problem: str = "",
        implement_denials: list[tuple[Denial, ...]] | None = None,
        fix_denials: list[tuple[Denial, ...]] | None = None,
        unchanged_commits: set[int] | None = None,
        skip_review_move: bool = False,
        hang_implement_times: int = 0,
        hang_fix_times: int = 0,
        hang_analysis_times: int = 0,
        hang_tests_times: int = 0,
        shutdown_implement_times: int = 0,
        limit_implement_times: int = 0,
        dead_sandbox: bool = False,
        usage_limit_implement_times: int = 0,
        usage_limit_fix_times: int = 0,
        usage_limit_resets_in: timedelta | None = None,
        resolve_usage_limit_times: int = 0,
        config: tuple[str, str | None, bool] = ("claude", None, False),
        limited: dict[str, timedelta | None] | None = None,
        target: RepoTarget = TARGET,
        spends: list[StageSpend] | None = None,
        fail_spend: bool = False,
        signatures: list[str] | None = None,
    ) -> None:
        self.init_providers(config, limited)
        # Assinatura de cada execução vermelha de run_tests, em ordem; esgotadas, "".
        self.signatures = list(signatures or [])
        self.target = target
        # Gasto devolvido por cada stage_spend, em ordem; esgotados, StageSpend().
        self.spends = list(spends or [])
        self.fail_spend = fail_spend
        self.spend_requests: list[StageSpendRequest] = []
        self._current = "claude"
        self.resolve_usage_limit_times = resolve_usage_limit_times
        # Primeiras execuções de implement_plan / implement_fix que batem o limite de uso
        # (`resets_at` = agora + usage_limit_resets_in; None = sem horário).
        self.usage_limit_implement_times = usage_limit_implement_times
        self.usage_limit_fix_times = usage_limit_fix_times
        self.usage_limit_resets_in = usage_limit_resets_in
        # Primeiras execuções que ficam sem heartbeat (queda do worker) e depois devolvem.
        self.hang_implement_times = hang_implement_times
        self.hang_fix_times = hang_fix_times
        self.hang_analysis_times = hang_analysis_times
        self.hang_tests_times = hang_tests_times
        # Primeiras execuções de implement_plan que terminam como parada planejada.
        self.shutdown_implement_times = shutdown_implement_times
        # Primeiras execuções de implement_plan que levantam o erro da política falsa.
        self.limit_implement_times = limit_implement_times
        self.implement_times: list = []
        # stop_session falha: o sandbox expirou.
        self.dead_sandbox = dead_sandbox
        self.repo_problem = repo_problem
        # move_issue para In Review pulado pela guarda de from_state (issue saiu de In Progress).
        self.skip_review_move = skip_review_move
        # Negativas devolvidas por cada execução de implement_plan / implement_fix, em ordem.
        self.implement_denials = list(implement_denials or [])
        self.fix_denials = list(fix_denials or [])
        # Commits (1 = o primeiro) em que a sessão não mudou nada: devolve o base_sha.
        self.unchanged_commits = unchanged_commits or set()
        self.not_in_progress = not_in_progress
        self.no_plan = no_plan
        # Quantas execuções de run_tests vêm vermelhas antes do verde.
        self.red_runs = red_runs
        self.fail_implement = fail_implement
        self.fail_commit = fail_commit
        self.analyses = list(analyses or [])
        self.answers = list(answers or [])
        # Checagens de In Progress depois da inicial que voltam True antes de voltar False.
        self.stop_after_checks = stop_after_checks
        # Antes de cada resposta certa, manda uma resposta com question_id de outra pergunta.
        self.wrong_answer_first = wrong_answer_first
        # Checagem de In Progress (número, contando a inicial) que falha de forma transitória
        # flaky_failures vezes antes de responder.
        self.flaky_check = flaky_check
        self.flaky_failures = flaky_failures
        # Primeiras execuções de implement_fix / analyze_failure que falham (não retentável).
        self.fail_fix_times = fail_fix_times
        self.fail_analysis_times = fail_analysis_times
        # Responde no primeiro poll da espera, com o id devolvido pelo post_comment.
        self.answer_on_poll = answer_on_poll
        # Resultado de cada sync_branch, em ordem; esgotados, up_to_date.
        self.syncs: list[SyncResult] = []
        # Resultado (ou exceção) de cada resolve_conflicts; esgotados, resolvido.
        self.resolutions: list = []
        self.conflict_requests: list[ResolveConflictsRequest] = []
        self.client: Client | None = None
        self.calls: list[str] = []
        # Eventos da execução (PER-18), fora de `calls`: não mudam as sequências.
        self.events: list[ExecutionEvent] = []
        self.fail_record_event = False
        # Metadados (PER-26), fora de `calls` pelo mesmo motivo.
        self.metadata: list = []
        self.fail_record_metadata = False
        self.moves: list[MoveIssueRequest] = []
        self.commits: list[CommitImplementationRequest] = []
        self.pulls: list[PullRequestRequest] = []
        self.analyze_requests: list[AnalyzeRequest] = []
        self.fix_requests: list[FixRequest] = []
        self.comments: list[CommentRequest] = []
        self.plan_requests: list[BranchRequest] = []
        self.clone_requests: list[CloneBranchRequest] = []
        self.implement_requests: list[ImplementRequest] = []
        self.test_requests: list[RunTestsRequest] = []
        self.progress_checks = 0
        self.clones = 0
        self.test_runs = 0
        # Com watch_polls, os search attributes no primeiro poll de status depois de um
        # comentário (espera de resposta ou da interrupção).
        self.watch_polls = False
        self.poll_attributes: TypedSearchAttributes | None = None

    def usage_limit(self) -> ApplicationError:
        return self.hit_limit(self._current, self.usage_limit_resets_in)

    @property
    def sandboxes_created(self) -> int:
        return self.calls.count("create_sandbox")

    @property
    def commit_messages(self) -> list[str]:
        return [c.message for c in self.commits]

    @activity.defn(name="move_issue")
    async def move_issue(self, request: MoveIssueRequest) -> bool:
        self.calls.append(f"move_issue:{request.to_state}")
        self.moves.append(request)
        if request.to_state == "In Review":
            return not self.skip_review_move
        if request.from_state != "In Progress":
            return True
        if self.not_in_progress:
            return False
        if self.watch_polls and self.comments and self.poll_attributes is None:
            self.poll_attributes = await workflow_attributes(self.client)
        if self.answer_on_poll is not None and self.comments:
            assert self.client is not None
            handle = self.client.get_workflow_handle(activity.info().workflow_id)
            await handle.signal(
                ImplementIssueWorkflow.human_answer,
                HumanAnswer(f"comment-{len(self.comments)}", "reply-1", self.answer_on_poll),
            )
            self.answer_on_poll = None
        if self.progress_checks + 1 == self.flaky_check and self.flaky_failures > 0:
            self.flaky_failures -= 1
            raise ApplicationError("Linear fora do ar")
        self.progress_checks += 1
        if self.stop_after_checks is None or self.progress_checks == 1:
            return True
        return self.progress_checks - 1 <= self.stop_after_checks

    @activity.defn(name="resolve_repo")
    async def resolve_repo(self, issue: PlanIssueInput) -> RepoResolution:
        self.calls.append("resolve_repo")
        if self.repo_problem:
            return RepoResolution(problem=self.repo_problem)
        return RepoResolution(target=self.target)

    @activity.defn(name="stage_spend")
    async def stage_spend(self, request: StageSpendRequest) -> StageSpend:
        self.calls.append("stage_spend")
        self.spend_requests.append(request)
        if self.fail_spend:
            raise ApplicationError("banco fora", non_retryable=True)
        return self.spends.pop(0) if self.spends else StageSpend()

    @activity.defn(name="plan_exists")
    async def plan_exists(self, request: BranchRequest) -> bool:
        self.calls.append("plan_exists")
        self.plan_requests.append(request)
        return not self.no_plan

    @activity.defn(name="create_sandbox")
    async def create_sandbox(self, issue_id: str) -> str:
        self.calls.append("create_sandbox")
        self.check_eligible()
        return "sbx-1"

    @activity.defn(name="clone_branch")
    async def clone_branch(self, request: CloneBranchRequest) -> str:
        self.calls.append("clone_branch")
        self.clone_requests.append(request)
        self.clones += 1
        return f"sha-{self.clones}"

    @activity.defn(name="implement_plan")
    async def implement_plan(self, request: ImplementRequest) -> SessionResult:
        self.calls.append("implement_plan")
        self._current = self.start_session()
        self.implement_requests.append(request)
        self.implement_times.append(activity.info().scheduled_time)
        if self.hang_implement_times > 0:
            self.hang_implement_times -= 1
            await hang()
        if self.shutdown_implement_times > 0:
            self.shutdown_implement_times -= 1
            raise session_interrupted_error()
        if self.limit_implement_times > 0:
            self.limit_implement_times -= 1
            raise ApplicationError("limite", type="FakeLimit", non_retryable=True)
        if self.usage_limit_implement_times > 0:
            self.usage_limit_implement_times -= 1
            raise self.usage_limit()
        if self.fail_implement:
            raise ApplicationError("claude falhou", non_retryable=True)
        denied = self.implement_denials.pop(0) if self.implement_denials else ()
        return SessionResult("Implementado.", denied)

    @activity.defn(name="analyze_failure")
    async def analyze_failure(self, request: AnalyzeRequest) -> FixAnalysis:
        self.calls.append("analyze_failure")
        self._current = self.start_session()
        self.analyze_requests.append(request)
        if self.hang_analysis_times > 0:
            self.hang_analysis_times -= 1
            await hang()
        if self.fail_analysis_times > 0:
            self.fail_analysis_times -= 1
            raise ApplicationError("análise sem plano", non_retryable=True)
        if self.analyses:
            return self.analyses.pop(0)
        return FixAnalysis("causa", plan="plano")

    @activity.defn(name="implement_fix")
    async def implement_fix(self, request: FixRequest) -> SessionResult:
        self.calls.append("implement_fix")
        self._current = self.start_session()
        self.fix_requests.append(request)
        if self.hang_fix_times > 0:
            self.hang_fix_times -= 1
            await hang()
        if self.fail_fix_times > 0:
            self.fail_fix_times -= 1
            raise ApplicationError("claude estourou max turns", non_retryable=True)
        if self.usage_limit_fix_times > 0:
            self.usage_limit_fix_times -= 1
            raise self.usage_limit()
        denied = self.fix_denials.pop(0) if self.fix_denials else ()
        return SessionResult("Corrigido.", denied)

    @activity.defn(name="post_comment")
    async def post_comment(self, request: CommentRequest) -> str:
        self.calls.append("post_comment")
        self.comments.append(request)
        # Só perguntas recebem resposta (avisos, como o do limite de uso, não).
        if self.answers and "precisa de uma decisão" in request.body:
            assert self.client is not None
            handle = self.client.get_workflow_handle(activity.info().workflow_id)
            # Sinal enviado (e aguardado) antes de a activity terminar: sem corrida com o
            # salto de tempo do ambiente de teste.
            if self.wrong_answer_first is not None:
                await handle.signal(
                    ImplementIssueWorkflow.human_answer,
                    HumanAnswer("outra-pergunta", "reply-0", self.wrong_answer_first),
                )
            await handle.signal(
                ImplementIssueWorkflow.human_answer,
                HumanAnswer(request.comment_id, "reply-1", self.answers.pop(0)),
            )
        return f"comment-{len(self.comments)}"

    @activity.defn(name="run_tests")
    async def run_tests(self, request: RunTestsRequest) -> TestRunResult:
        self.calls.append("run_tests")
        self.test_requests.append(request)
        self.test_runs += 1
        if self.hang_tests_times > 0:
            self.hang_tests_times -= 1
            await hang()
        if self.test_runs > self.red_runs:
            return TestRunResult(passed=True, output="FAILED test_a")
        signature = self.signatures.pop(0) if self.signatures else ""
        return TestRunResult(False, "FAILED test_a", ("test_a",) if signature else (), signature)

    @activity.defn(name="commit_implementation")
    async def commit_implementation(self, request: CommitImplementationRequest) -> str:
        self.calls.append("commit_implementation")
        self.commits.append(request)
        if self.fail_commit:
            raise ApplicationError("push falhou", non_retryable=True)
        if len(self.commits) in self.unchanged_commits:
            return request.base_sha
        return f"{request.base_sha}-new"

    @activity.defn(name="sync_branch")
    async def sync_branch(self, request: BranchRequest) -> SyncResult:
        self.calls.append("sync_branch")
        if self.syncs:
            return self.syncs.pop(0)
        return SyncResult("up_to_date", "main")

    @activity.defn(name="resolve_conflicts")
    async def resolve_conflicts(self, request: ResolveConflictsRequest) -> ConflictResolution:
        self.calls.append("resolve_conflicts")
        self._current = self.start_session()
        self.conflict_requests.append(request)
        if self.resolve_usage_limit_times > 0:
            self.resolve_usage_limit_times -= 1
            raise self.usage_limit()
        if not self.resolutions:
            return ConflictResolution(("a.py",), (), SessionResult("Resolvido."))
        resolution = self.resolutions.pop(0)
        if isinstance(resolution, Exception):
            raise resolution
        return resolution

    @activity.defn(name="kill_sandbox")
    async def kill_sandbox(self, sandbox_id: str) -> None:
        self.calls.append("kill_sandbox")

    @activity.defn(name="stop_session")
    async def stop_session(self, request: StopSessionRequest) -> None:
        self.calls.append("stop_session")
        if self.dead_sandbox:
            raise ApplicationError("sandbox não encontrado", non_retryable=True)

    @activity.defn(name="open_pull_request")
    async def open_pull_request(self, request: PullRequestRequest) -> str:
        self.calls.append("open_pull_request")
        self.pulls.append(request)
        return PR_URL

    @activity.defn(name="token_usage_report")
    async def token_usage_report(self, request: UsageReportRequest) -> str:
        self.calls.append(f"token_usage_report:final={request.final}")
        return "relatório"

    @activity.defn(name="upsert_comment")
    async def upsert_comment(self, request: CommentRequest) -> str:
        self.calls.append("upsert_comment")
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
    async def record_pull(self, record: PullRecord) -> None:
        if self.fail_record_metadata:
            raise ApplicationError("db travado", non_retryable=True)
        self.metadata.append(record)


def activities(fake: FakeActivities) -> list:
    return [
        fake.record_event,
        fake.record_issue,
        fake.record_pull,
        fake.resolve_repo,
        fake.move_issue,
        fake.plan_exists,
        fake.create_sandbox,
        fake.clone_branch,
        fake.implement_plan,
        fake.analyze_failure,
        fake.implement_fix,
        fake.post_comment,
        fake.run_tests,
        fake.commit_implementation,
        fake.kill_sandbox,
        fake.stop_session,
        fake.sync_branch,
        fake.resolve_conflicts,
        fake.open_pull_request,
        fake.token_usage_report,
        fake.upsert_comment,
        fake.provider_availability,
        fake.stage_spend,
    ]


class TestImplementIssueWorkflow(SharedTemporalTestCase):
    async def run_workflow(self, fake: FakeActivities) -> ImplementResult:
        task_queue = f"test-{uuid.uuid4()}"
        with mock.patch.object(interruptions, "SESSION_HEARTBEAT_TIMEOUT", timedelta(milliseconds=300)):
            return await self._run_workflow(fake, task_queue)

    async def _run_workflow(self, fake: FakeActivities, task_queue: str) -> ImplementResult:
        fake.client = self.client
        async with Worker(
            self.client,
            task_queue=task_queue,
            workflows=[ImplementIssueWorkflow],
            activities=activities(fake),
        ):
            self.workflow_id = f"implement-issue-{uuid.uuid4()}"
            return await self.client.execute_workflow(
                ImplementIssueWorkflow.run,
                ISSUE,
                id=self.workflow_id,
                task_queue=task_queue,
            )

    async def search_attributes(self) -> TypedSearchAttributes:
        handle = self.client.get_workflow_handle(self.workflow_id)
        return (await handle.describe()).typed_search_attributes

    async def test_publishes_stage_and_pr_opened_outcome(self) -> None:
        await self.run_workflow(FakeActivities())
        attrs = await self.search_attributes()
        self.assertEqual(attrs.get(issue_state.STAGE), "implement")
        self.assertEqual(attrs.get(issue_state.OUTCOME), "pr_opened")

    async def test_skipped_outcome(self) -> None:
        await self.run_workflow(FakeActivities(not_in_progress=True))
        self.assertEqual((await self.search_attributes()).get(issue_state.OUTCOME), "skipped")

    async def test_happy_path(self) -> None:
        fake = FakeActivities()
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertEqual(
            fake.calls,
            [
                "move_issue:In Progress",
                "resolve_repo",
                "plan_exists",
                "sync_branch",
                "create_sandbox",
                "clone_branch",
                "implement_plan",
                "run_tests",
                "commit_implementation",
                "kill_sandbox",
                "open_pull_request",
                "token_usage_report:final=False",
                "upsert_comment",
                "move_issue:In Review",
            ],
        )
        self.assertEqual(
            fake.moves[0],
            MoveIssueRequest(
                "issue-1",
                to_state="In Progress",
                from_state="In Progress",
                require_states=("In Review", "In Planning"),
            ),
        )
        self.assertEqual(
            fake.moves[-1],
            MoveIssueRequest("issue-1", to_state="In Review", from_state="In Progress"),
        )
        self.assertEqual(fake.commits[0].base_sha, "sha-1")
        self.assertEqual(fake.commits[0].message, "feat: implementa ENG-12")
        self.assertIs(fake.commits[0].require_changes, True)
        self.assertEqual(
            fake.pulls, [PullRequestRequest("ENG-12", "Adicionar login", ISSUE.url, TARGET)]
        )

    async def test_in_review_move_skipped_by_guard_is_not_an_error(self) -> None:
        # Issue cancelada (ou movida à mão) depois da PR: a guarda não sobrescreve o status.
        fake = FakeActivities(skip_review_move=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertEqual(
            fake.moves[-1],
            MoveIssueRequest("issue-1", to_state="In Review", from_state="In Progress"),
        )

    async def test_publishes_before_in_review(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(
            fake.calls[-4:],
            [
                "open_pull_request",
                "token_usage_report:final=False",
                "upsert_comment",
                "move_issue:In Review",
            ],
        )

    async def test_publishes_when_stopped(self) -> None:
        fake = FakeActivities(red_runs=3, stop_after_checks=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertEqual(
            fake.calls[-2:], ["token_usage_report:final=False", "upsert_comment"]
        )

    async def test_skips_when_not_in_progress(self) -> None:
        fake = FakeActivities(not_in_progress=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "skipped"))
        self.assertEqual(fake.calls, ["move_issue:In Progress"])

    async def test_no_plan_moves_back_to_planning(self) -> None:
        fake = FakeActivities(no_plan=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "no_plan"))
        self.assertEqual(
            fake.calls,
            ["move_issue:In Progress", "resolve_repo", "plan_exists", "move_issue:In Planning"],
        )
        self.assertEqual(
            fake.moves[-1],
            MoveIssueRequest("issue-1", to_state="In Planning", from_state="In Progress"),
        )

    async def test_target_reaches_every_repo_activity(self) -> None:
        fake = FakeActivities(red_runs=1)
        await self.run_workflow(fake)
        self.assertEqual(fake.plan_requests, [BranchRequest("ENG-12", TARGET)])
        self.assertEqual(len(fake.clone_requests), 3)
        self.assertTrue(all(r.target == TARGET for r in fake.clone_requests))
        self.assertEqual([r.target for r in fake.implement_requests], [TARGET])
        self.assertEqual([r.target for r in fake.analyze_requests], [TARGET])
        self.assertEqual([r.target for r in fake.fix_requests], [TARGET])
        self.assertEqual(
            fake.test_requests,
            [RunTestsRequest("sbx-1", TARGET), RunTestsRequest("sbx-1", TARGET, round=1)],
        )
        self.assertEqual([r.round for r in fake.test_requests], [None, 1])
        self.assertEqual([c.target for c in fake.commits], [TARGET, TARGET])
        self.assertEqual([p.target for p in fake.pulls], [TARGET])

    async def test_repo_problem_after_status_check(self) -> None:
        fake = FakeActivities(repo_problem="o projeto App não tem link para um repo do GitHub")
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(fake.calls, ["move_issue:In Progress", "resolve_repo", "post_comment"])
        self.assertIn("o projeto App não tem link", fake.comments[0].body)

    async def test_skipped_issue_does_not_resolve(self) -> None:
        fake = FakeActivities(not_in_progress=True)
        await self.run_workflow(fake)
        self.assertNotIn("resolve_repo", fake.calls)

    async def test_red_then_fixed_opens_pr(self) -> None:
        fake = FakeActivities(red_runs=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertEqual(
            fake.calls,
            [
                "move_issue:In Progress",
                "resolve_repo",
                "plan_exists",
                "sync_branch",
                "create_sandbox",
                "clone_branch",
                "implement_plan",
                "run_tests",
                "commit_implementation",
                "kill_sandbox",
                "move_issue:In Progress",
                "create_sandbox",
                "clone_branch",
                "analyze_failure",
                "kill_sandbox",
                "create_sandbox",
                "clone_branch",
                "implement_fix",
                "run_tests",
                "commit_implementation",
                "kill_sandbox",
                "open_pull_request",
                "token_usage_report:final=False",
                "upsert_comment",
                "move_issue:In Review",
            ],
        )
        self.assertEqual(fake.commits[0].message, "wip: tentativa 0 de ENG-12 (testes vermelhos)")
        self.assertFalse(fake.commits[0].require_changes)
        self.assertEqual(fake.commits[1].message, "feat: implementa ENG-12")
        # Já houve checkpoint: a correção pode não mudar nada e ainda assim valer.
        self.assertFalse(fake.commits[1].require_changes)
        self.assertEqual(fake.analyze_requests[0].test_output, "FAILED test_a")
        self.assertEqual(fake.fix_requests[0].plan, "plano")
        self.assertEqual(fake.fix_requests[0].analysis, "causa")
        # Rodada da sessão de correção no banco de tokens (PER-45).
        self.assertEqual(fake.fix_requests[0].attempt, 1)

    async def test_passes_previous_attempts_to_analysis(self) -> None:
        fake = FakeActivities(red_runs=5)
        await self.run_workflow(fake)
        self.assertEqual([a.number for a in fake.analyze_requests[-1].attempts], [2, 3, 4])

    async def test_question_waits_for_answer_and_reanalyzes(self) -> None:
        fake = FakeActivities(
            red_runs=1,
            answers=["Use bcrypt"],
            analyses=[
                FixAnalysis("causa", question="bcrypt ou argon2?"),
                FixAnalysis("causa", plan="plano"),
            ],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertIn("bcrypt ou argon2?", fake.comments[0].body)
        self.assertIn("nesta thread", fake.comments[0].body)
        self.assertEqual(fake.comments[0].issue_id, "issue-1")
        self.assertEqual(
            fake.analyze_requests[1].clarifications,
            (Clarification("bcrypt ou argon2?", "Use bcrypt"),),
        )
        self.assertEqual(
            fake.fix_requests[0].clarifications,
            (Clarification("bcrypt ou argon2?", "Use bcrypt"),),
        )
        # Pergunta não conta tentativa.
        self.assertEqual(fake.calls.count("implement_fix"), 1)

    async def test_ignores_answer_to_other_question(self) -> None:
        fake = FakeActivities(
            red_runs=1,
            answers=["certa"],
            wrong_answer_first="errada",
            analyses=[FixAnalysis("causa", question="?")],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.analyze_requests[1].clarifications), 1)
        self.assertEqual(fake.analyze_requests[1].clarifications[0].answer, "certa")

    async def test_asks_after_max_attempts(self) -> None:
        fake = FakeActivities(red_runs=6, answers=["tente mockar o relógio"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.comments), 1)
        self.assertIn("Fiz 5 tentativas", fake.comments[0].body)
        self.assertEqual(fake.calls.count("implement_fix"), 6)
        self.assertEqual(
            fake.analyze_requests[-1].clarifications,
            (
                Clarification(
                    "Fiz 5 tentativas de correção e os testes continuam vermelhos."
                    " Como devo seguir?",
                    "tente mockar o relógio",
                ),
            ),
        )

    async def test_stuck_question_records_question_and_answer(self) -> None:
        fake = FakeActivities(red_runs=6, answers=["tente mockar o relógio"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        question, answer = fake.events
        self.assertEqual(question.kind, "question")
        self.assertEqual(question.reason, "fix_limit")
        self.assertEqual(question.level, "WARNING")
        # O id que o fake post_comment devolve (o do Linear), não o gerado pelo workflow.
        self.assertEqual(question.comment_id, "comment-1")
        self.assertEqual(
            question.text,
            "Fiz 5 tentativas de correção e os testes continuam vermelhos. Como devo seguir?",
        )
        self.assertIn("Fiz 5 tentativas", question.detail)
        self.assertEqual(
            datetime.fromisoformat(question.expires_at)
            - datetime.fromisoformat(question.created_at),
            timedelta(days=7),
        )
        self.assertEqual(answer.kind, "answer")
        self.assertEqual(answer.level, "INFO")
        self.assertEqual(answer.question_key, question.key)
        self.assertEqual(answer.text, "tente mockar o relógio")

    def _analysis_question_fake(self) -> FakeActivities:
        return FakeActivities(
            red_runs=1,
            answers=["Use bcrypt"],
            analyses=[
                FixAnalysis("causa", question="bcrypt ou argon2?"),
                FixAnalysis("causa", plan="plano"),
            ],
        )

    async def test_analysis_question_reason_is_decision(self) -> None:
        fake = self._analysis_question_fake()
        await self.run_workflow(fake)
        [question] = [e for e in fake.events if e.kind == "question"]
        self.assertEqual(question.reason, "decision")
        self.assertEqual(question.text, "bcrypt ou argon2?")
        self.assertEqual(question.detail, "bcrypt ou argon2?")
        [answer] = [e for e in fake.events if e.kind == "answer"]
        self.assertEqual(answer.question_key, question.key)

    async def test_record_event_failure_does_not_break_workflow(self) -> None:
        baseline = self._analysis_question_fake()
        await self.run_workflow(baseline)
        fake = self._analysis_question_fake()
        fake.fail_record_event = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, OUTCOME_PR_OPENED)
        self.assertEqual(fake.calls, baseline.calls)
        self.assertEqual(fake.events, [])

    async def test_records_issue_and_open_pull(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertEqual(
            fake.metadata,
            [
                IssueRecordRequest(ISSUE.issue_id, target=TARGET, started=True),
                PullRecord(ISSUE.issue_id, PR_URL, PR_OPEN),
            ],
        )

    async def test_record_metadata_failure_does_not_break_workflow(self) -> None:
        baseline = FakeActivities()
        await self.run_workflow(baseline)
        fake = FakeActivities()
        fake.fail_record_metadata = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, OUTCOME_PR_OPENED)
        self.assertEqual(result.pr_url, PR_URL)
        self.assertEqual(fake.calls, baseline.calls)
        self.assertEqual(fake.metadata, [])

    def _questions(self, fake: FakeActivities) -> list[int]:
        """Índices, em `fake.calls`, dos post_comment que são perguntas."""
        posts = [i for i, call in enumerate(fake.calls) if call == "post_comment"]
        asked = [c for c in fake.comments]
        return [i for i, c in zip(posts, asked) if "precisa de uma decisão" in c.body]

    async def test_budget_asks_before_session_and_answer_releases_block(self) -> None:
        spends = [StageSpend(0.5), StageSpend(2.1), StageSpend(2.2), StageSpend(2.3)]
        fake = FakeActivities(
            target=BUDGET_TARGET, red_runs=1, spends=spends, answers=["pode seguir"]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        [question] = self._questions(fake)
        self.assertIn("US$ 2,10", fake.comments[0].body)
        self.assertIn("US$ 2,00", fake.comments[0].body)
        sandboxes = [i for i, call in enumerate(fake.calls) if call == "create_sandbox"]
        self.assertLess(sandboxes[0], question)
        self.assertLess(question, sandboxes[1])
        self.assertEqual(
            fake.analyze_requests[0].clarifications[0],
            Clarification(
                budget_label(StageSpend(2.1), BUDGET_TARGET.budget, "implement"), "pode seguir"
            ),
        )
        self.assertEqual(fake.calls.count("stage_spend"), 4)

    async def test_budget_asks_again_when_one_block_is_not_enough(self) -> None:
        fake = FakeActivities(
            target=BUDGET_TARGET,
            spends=[StageSpend(5.0), StageSpend(5.0)],
            answers=["a", "b"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        first, second = self._questions(fake)
        self.assertNotIn("create_sandbox", fake.calls[first:second])
        self.assertIn("US$ 6,00", fake.comments[1].body)
        self.assertEqual(fake.sandboxes_created, 1)

    async def test_budget_question_stops_when_issue_leaves(self) -> None:
        fake = FakeActivities(
            target=BUDGET_TARGET, spends=[StageSpend(3.0)], stop_after_checks=0
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "stopped"))
        self.assertEqual(fake.sandboxes_created, 0)

    async def test_budget_reads_current_run(self) -> None:
        fake = FakeActivities(target=BUDGET_TARGET)
        await self.run_workflow(fake)
        request = fake.spend_requests[0]
        self.assertTrue(request.workflow_id.startswith("implement-issue-"))
        self.assertNotEqual(request.run_id, "")

    async def test_disabled_budget_skips_activity(self) -> None:
        fake = FakeActivities()
        await self.run_workflow(fake)
        self.assertNotIn("stage_spend", fake.calls)

    async def test_budget_read_failure_does_not_block(self) -> None:
        fake = FakeActivities(target=BUDGET_TARGET, fail_spend=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertIn("implement_plan", fake.calls)

    async def test_same_signature_twice_asks(self) -> None:
        fake = FakeActivities(
            red_runs=3, signatures=["s0", "s1", "s1"], answers=["olhe o .claude"]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        [question] = self._questions(fake)
        self.assertIn("tentativas 1 e 2", fake.comments[0].body)
        fixes = [i for i, call in enumerate(fake.calls) if call == "implement_fix"]
        analyses = [i for i, call in enumerate(fake.calls) if call == "analyze_failure"]
        self.assertLess(fixes[1], question)
        self.assertLess(question, analyses[2])
        self.assertEqual(
            fake.analyze_requests[2].clarifications,
            (Clarification(STAGNATION_QUESTION.format(a=1, b=2), "olhe o .claude"),),
        )
        self.assertEqual(fake.calls.count("implement_fix"), 3)

    async def test_answer_resets_stagnation(self) -> None:
        fake = FakeActivities(red_runs=4, signatures=["s0", "s1", "s1", "s1"], answers=["siga"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(self._questions(fake)), 1)
        self.assertEqual(fake.calls.count("implement_fix"), 4)

    async def test_initial_implementation_does_not_count_for_stagnation(self) -> None:
        fake = FakeActivities(red_runs=2, signatures=["s1", "s1"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.comments, [])

    async def test_different_signatures_do_not_ask(self) -> None:
        fake = FakeActivities(red_runs=3, signatures=["a", "b", "c"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.comments, [])

    async def test_failed_fix_session_feeds_the_loop(self) -> None:
        fake = FakeActivities(red_runs=1, fail_fix_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertEqual(fake.calls.count("implement_fix"), 2)
        # A sessão que falhou não roda testes, mas ainda faz checkpoint do que mudou.
        self.assertEqual(fake.calls.count("run_tests"), 2)
        self.assertEqual(
            [c.message for c in fake.commits],
            [
                "wip: tentativa 0 de ENG-12 (testes vermelhos)",
                "wip: tentativa 1 de ENG-12 (correção falhou)",
                "feat: implementa ENG-12",
            ],
        )
        self.assertFalse(fake.commits[1].require_changes)
        failed = "implement_fix falhou: claude estourou max turns"
        self.assertEqual(fake.analyze_requests[1].test_output, failed)
        self.assertEqual(fake.analyze_requests[1].attempts[0].test_output, failed)
        self.assertEqual(fake.calls.count("create_sandbox"), fake.calls.count("kill_sandbox"))

    async def test_failed_fix_checkpoint_failure_still_feeds_the_loop(self) -> None:
        fake = FakeActivities(red_runs=1, fail_fix_times=1)
        original_commit = fake.commit_implementation

        @activity.defn(name="commit_implementation")
        async def commit_implementation(request: CommitImplementationRequest) -> str:
            if "correção falhou" in request.message:
                fake.calls.append("commit_implementation")
                raise ApplicationError("push falhou", non_retryable=True)
            return await original_commit(request)

        fake.commit_implementation = commit_implementation  # type: ignore[method-assign]
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("create_sandbox"), fake.calls.count("kill_sandbox"))

    async def test_failed_analysis_session_feeds_the_loop(self) -> None:
        fake = FakeActivities(red_runs=1, fail_analysis_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertEqual(fake.calls.count("analyze_failure"), 2)
        self.assertEqual(fake.calls.count("implement_fix"), 1)
        (attempt,) = fake.analyze_requests[1].attempts
        self.assertEqual(attempt.number, 1)
        self.assertEqual(attempt.analysis, "análise falhou: análise sem plano")
        self.assertEqual(attempt.test_output, "FAILED test_a")
        self.assertEqual(fake.analyze_requests[1].test_output, "FAILED test_a")
        self.assertEqual(fake.calls.count("create_sandbox"), fake.calls.count("kill_sandbox"))

    async def test_failed_analyses_count_toward_max_attempts(self) -> None:
        fake = FakeActivities(red_runs=1, fail_analysis_times=5, answers=["siga"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.comments), 1)
        self.assertIn("Fiz 5 tentativas", fake.comments[0].body)
        self.assertNotIn("implement_fix", fake.calls[: fake.calls.index("post_comment")])

    async def test_truncates_analysis_in_attempts(self) -> None:
        fake = FakeActivities(red_runs=2, analyses=[FixAnalysis("x" * 5000, plan="plano")])
        await self.run_workflow(fake)
        self.assertEqual(len(fake.fix_requests[0].analysis), 5000)
        self.assertEqual(len(fake.analyze_requests[1].attempts[0].analysis), 3000)

    async def test_answer_to_returned_comment_id(self) -> None:
        fake = FakeActivities(
            red_runs=1,
            answer_on_poll="Use bcrypt",
            analyses=[FixAnalysis("causa", question="bcrypt ou argon2?")],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(
            fake.analyze_requests[1].clarifications,
            (Clarification("bcrypt ou argon2?", "Use bcrypt"),),
        )

    async def test_noop_fix_keeps_looping(self) -> None:
        fake = FakeActivities(red_runs=2)
        self.assertEqual((await self.run_workflow(fake)).outcome, "pr_opened")
        self.assertEqual([c.require_changes for c in fake.commits], [False, False, False])

    async def test_stops_when_issue_leaves_in_progress(self) -> None:
        fake = FakeActivities(red_runs=3, stop_after_checks=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "stopped"))
        self.assertNotIn("open_pull_request", fake.calls)
        self.assertEqual(fake.calls.count("create_sandbox"), fake.calls.count("kill_sandbox"))
        self.assertEqual(fake.calls.count("implement_fix"), 1)

    async def test_conflict_is_resolved_and_merge_pushed_before_implementing(self) -> None:
        fake = FakeActivities()
        fake.syncs = [SyncResult("conflict", "main")]
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        self.assertEqual(
            fake.calls[:12],
            [
                "move_issue:In Progress",
                "resolve_repo",
                "plan_exists",
                "sync_branch",
                "create_sandbox",
                "clone_branch",
                "resolve_conflicts",
                "commit_implementation",
                "kill_sandbox",
                "sync_branch",
                "create_sandbox",
                "clone_branch",
            ],
        )
        self.assertTrue(fake.clone_requests[0].full_history)
        self.assertFalse(fake.clone_requests[1].full_history)
        self.assertEqual(fake.conflict_requests[0].base_branch, "main")
        self.assertEqual(fake.conflict_requests[0].target, TARGET)
        merge_commit = fake.commits[0]
        self.assertEqual(merge_commit.message, "merge: main em factory/ENG-12")
        self.assertEqual(merge_commit.base_sha, "sha-1")
        self.assertFalse(merge_commit.require_changes)

    async def test_unresolved_conflict_asks_and_answer_syncs_again(self) -> None:
        fake = FakeActivities(answers=["resolvi à mão"])
        fake.syncs = [SyncResult("conflict", "main")]
        fake.resolutions = [
            ConflictResolution(("a.py",), ("a.py",), SessionResult("Não deu."))
        ]
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("sync_branch"), 2)
        self.assertEqual(fake.calls.count("resolve_conflicts"), 1)
        question = fake.comments[0].body
        self.assertIn("`a.py`", question)
        self.assertIn("Não deu.", question)
        self.assertIn("`main`", question)
        # Nada empurrado pela sessão que não resolveu: o primeiro commit é o da implementação.
        self.assertEqual(fake.commits[0].message, "feat: implementa ENG-12")
        clarification = fake.implement_requests[0].clarifications[0]
        self.assertEqual(clarification.answer, "resolvi à mão")
        self.assertIn("Conflito de merge", clarification.question)

    async def test_failed_conflict_session_asks_and_stop_ends_without_implementing(self) -> None:
        fake = FakeActivities(stop_after_checks=0)
        fake.syncs = [SyncResult("conflict", "main")]
        fake.resolutions = [ApplicationError("claude caiu", non_retryable=True)]
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "stopped"))
        self.assertIn("claude caiu", fake.comments[0].body)
        self.assertNotIn("implement_plan", fake.calls)
        self.assertEqual(fake.calls[-2:], ["token_usage_report:final=False", "upsert_comment"])

    async def test_conflict_again_after_resolution_asks_without_new_session(self) -> None:
        fake = FakeActivities(answers=["ok"])
        fake.syncs = [SyncResult("conflict", "main"), SyncResult("conflict", "main")]
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("resolve_conflicts"), 1)
        self.assertEqual(fake.calls.count("sync_branch"), 3)
        self.assertIn("continuou depois de uma resolução", fake.comments[0].body)

    async def test_stops_while_waiting_for_answer(self) -> None:
        fake = FakeActivities(
            red_runs=1, stop_after_checks=1, analyses=[FixAnalysis("causa", question="?")]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "stopped"))
        self.assertEqual(len(fake.comments), 1)
        self.assertNotIn("implement_fix", fake.calls)

    async def test_transient_status_check_failure_does_not_fail_workflow(self) -> None:
        # 3ª checagem = primeiro poll da espera; falha mais vezes que MOVE_ISSUE_RETRY permite.
        fake = FakeActivities(
            red_runs=1,
            stop_after_checks=1,
            analyses=[FixAnalysis("causa", question="?")],
            flaky_check=3,
            flaky_failures=6,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "stopped"))
        self.assertEqual(fake.flaky_failures, 0)

    async def test_fails_without_answer_in_seven_days(self) -> None:
        fake = FakeActivities(red_runs=1, analyses=[FixAnalysis("causa", question="?")])
        fake.watch_polls = True
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertNotIn("open_pull_request", fake.calls)
        self.assertNotIn("implement_fix", fake.calls)
        assert fake.poll_attributes is not None
        self.assertIs(fake.poll_attributes.get(issue_state.WAITING), True)
        attrs = await self.search_attributes()
        self.assertEqual(attrs.get(issue_state.OUTCOME), "failed")
        self.assertIs(attrs.get(issue_state.WAITING), False)
        self.assertIsNone(attrs.get(issue_state.WAITING_REASON))

    async def test_analysis_question_publishes_waiting_until_answered(self) -> None:
        fake = FakeActivities(
            red_runs=1,
            answer_on_poll="Use bcrypt",
            analyses=[
                FixAnalysis("causa", question="bcrypt ou argon2?"),
                FixAnalysis("causa", plan="plano"),
            ],
        )
        fake.watch_polls = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        waiting = fake.poll_attributes
        assert waiting is not None
        self.assertIs(waiting.get(issue_state.WAITING), True)
        self.assertEqual(waiting.get(issue_state.WAITING_REASON), "decision")
        self.assertEqual(waiting.get(issue_state.ACTIVITY), "analyze_failure")
        attrs = await self.search_attributes()
        self.assertIs(attrs.get(issue_state.WAITING), False)
        self.assertIsNone(attrs.get(issue_state.WAITING_REASON))

    async def test_publishes_fix_attempt(self) -> None:
        # Implementação e correção 1 vermelhas; correção 2 verde.
        fake = FakeActivities(red_runs=2)
        await self.run_workflow(fake)
        self.assertEqual(fake.calls.count("implement_fix"), 2)
        self.assertEqual((await self.search_attributes()).get(issue_state.ATTEMPT), 2)

    async def test_fix_limit_question_publishes_attempt_and_answer_restarts_count(self) -> None:
        fake = FakeActivities(red_runs=MAX_FIX_ATTEMPTS + 1, answer_on_poll="siga")
        fake.watch_polls = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        waiting = fake.poll_attributes
        assert waiting is not None
        self.assertEqual(waiting.get(issue_state.ATTEMPT), MAX_FIX_ATTEMPTS)
        self.assertEqual(waiting.get(issue_state.WAITING_REASON), "fix_limit")
        self.assertEqual((await self.search_attributes()).get(issue_state.ATTEMPT), 1)

    async def test_kills_sandbox_on_implement_failure(self) -> None:
        fake = FakeActivities(fail_implement=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(fake.calls[-1], "kill_sandbox")
        self.assertNotIn("run_tests", fake.calls)
        self.assertNotIn("open_pull_request", fake.calls)

    async def test_kills_sandbox_on_commit_failure(self) -> None:
        fake = FakeActivities(fail_commit=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(fake.calls[-1], "kill_sandbox")
        self.assertIn("commit_implementation", fake.calls)
        self.assertNotIn("open_pull_request", fake.calls)

    async def test_failure_records_error_event(self) -> None:
        fake = FakeActivities(fail_commit=True)
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        failure = fake.events[-1]
        self.assertEqual(failure.kind, "failure")
        self.assertEqual(failure.level, "ERROR")
        self.assertEqual(failure.activity, "commit_implementation")
        self.assertIn("push falhou", failure.text)

    async def test_answer_timeout_records_failure(self) -> None:
        fake = FakeActivities(red_runs=1, analyses=[FixAnalysis("causa", question="?")])
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        failure = fake.events[-1]
        self.assertEqual(failure.kind, "failure")
        self.assertIsNone(failure.activity)
        self.assertIn("sem resposta em 7 dias", failure.text)

    async def test_question_closed_when_issue_leaves_state(self) -> None:
        fake = FakeActivities(
            target=BUDGET_TARGET, spends=[StageSpend(3.0)], stop_after_checks=0
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, OUTCOME_STOPPED)
        question, stopped = fake.events
        self.assertEqual(question.kind, "question")
        self.assertEqual(stopped.kind, "stopped")
        self.assertEqual(stopped.level, "INFO")
        self.assertEqual(stopped.workflow_id, question.workflow_id)
        self.assertIn("In Progress", stopped.text)


    # Sessão bloqueada (negativa de permissão ou correção sem progresso): pergunta no Linear e a
    # resposta dispara uma sessão só.

    async def test_initial_denial_asks_before_pr(self) -> None:
        fake = FakeActivities(implement_denials=[(DENIED,)], answers=["liberei"])
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "pr_opened", PR_URL))
        (comment,) = fake.comments
        for text in ("implementação", "`Edit` em `.claude/commands/x.md`", "Implementado.",
                     "nesta thread", "fora de In Progress e de volta"):
            self.assertIn(text, comment.body)
        self.assertEqual(fake.calls.count("implement_plan"), 2)
        self.assertNotIn("analyze_failure", fake.calls)
        self.assertEqual(fake.implement_requests[0].clarifications, ())
        self.assertEqual(fake.implement_requests[1].clarifications[0].answer, "liberei")
        # O trabalho parcial da sessão bloqueada fica num checkpoint wip, sem PR.
        self.assertEqual(
            fake.commits[0].message, "wip: tentativa 0 de ENG-12 (edição negada)"
        )
        self.assertLess(fake.calls.index("post_comment"), fake.calls.index("open_pull_request"))

    async def test_initial_denial_without_changes_does_not_fail(self) -> None:
        fake = FakeActivities(
            implement_denials=[(DENIED,)], unchanged_commits={1}, answers=["liberei"]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertFalse(fake.commits[0].require_changes)
        self.assertEqual(len(fake.comments), 1)

    async def test_initial_green_without_changes_still_fails(self) -> None:
        fake = FakeActivities(unchanged_commits={1})

        @activity.defn(name="commit_implementation")
        async def commit_implementation(request: CommitImplementationRequest) -> str:
            fake.commits.append(request)
            if request.require_changes:
                raise ApplicationError("o agente não fez mudanças", non_retryable=True)
            return request.base_sha

        fake.commit_implementation = commit_implementation  # type: ignore[method-assign]
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertTrue(fake.commits[0].require_changes)

    async def test_fix_denial_with_partial_changes_keeps_checkpoint(self) -> None:
        fake = FakeActivities(red_runs=2, fix_denials=[(DENIED,)], answers=["liberei"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(
            [c.message for c in fake.commits],
            [
                "wip: tentativa 0 de ENG-12 (testes vermelhos)",
                "wip: tentativa 1 de ENG-12 (edição negada)",
                "feat: implementa ENG-12",
            ],
        )
        (comment,) = fake.comments
        self.assertIn("correção (tentativa 1)", comment.body)
        self.assertIn("`Edit` em `.claude/commands/x.md`", comment.body)
        # A resposta roda uma correção com o mesmo plano, sem reanalisar.
        self.assertEqual(fake.calls.count("analyze_failure"), 1)
        self.assertEqual(fake.calls.count("implement_fix"), 2)
        self.assertEqual(fake.fix_requests[1].plan, "plano")
        self.assertEqual(fake.fix_requests[1].clarifications[0].answer, "liberei")

    async def test_same_denial_after_answer_asks_again(self) -> None:
        fake = FakeActivities(
            red_runs=10, fix_denials=[(DENIED,), (DENIED,)], answers=["liberei", "agora vai"]
        )
        fake.red_runs = 3  # tentativa 0, correção negada, correção negada de novo; depois verde
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.comments), 2)
        self.assertTrue(all("`Edit` em `.claude/commands/x.md`" in c.body for c in fake.comments))
        self.assertFalse(any("tentativas de correção" in c.body for c in fake.comments))
        # Uma sessão por resposta, não uma rodada de MAX_FIX_ATTEMPTS.
        self.assertEqual(fake.calls.count("implement_fix"), 3)
        self.assertEqual(fake.calls.count("analyze_failure"), 1)

    async def test_red_without_changes_asks(self) -> None:
        fake = FakeActivities(red_runs=2, unchanged_commits={2}, answers=["olhe o fixture"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        (comment,) = fake.comments
        self.assertIn("não mudou nenhum arquivo", comment.body)
        self.assertIn("Corrigido.", comment.body)
        self.assertIn("FAILED test_a", comment.body)
        self.assertEqual(fake.calls.count("analyze_failure"), 1)
        self.assertEqual(fake.calls.count("implement_fix"), 2)

    async def test_green_without_new_diff_after_checkpoint(self) -> None:
        fake = FakeActivities(red_runs=1, unchanged_commits={2})
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.comments, [])
        self.assertFalse(fake.commits[1].require_changes)

    async def test_attempt_carries_session_diagnosis(self) -> None:
        fake = FakeActivities(red_runs=3, unchanged_commits={2}, answers=["siga"])
        await self.run_workflow(fake)
        attempt = fake.analyze_requests[1].attempts[0]
        self.assertEqual(attempt.summary, "Corrigido.")
        self.assertFalse(attempt.changed)
        self.assertEqual(attempt.denied, ())

    async def test_stops_while_waiting_after_denial(self) -> None:
        fake = FakeActivities(implement_denials=[(DENIED,)], stop_after_checks=0)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ImplementResult("ENG-12", "stopped"))
        self.assertEqual(len(fake.comments), 1)
        self.assertEqual(fake.calls.count("implement_plan"), 1)
        self.assertNotIn("open_pull_request", fake.calls)


    async def test_implement_heartbeat_timeout_repeats_session(self) -> None:
        fake = FakeActivities(hang_implement_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("implement_plan"), 2)
        self.assertEqual(fake.commits[0].message, "wip: implementação de ENG-12 (sessão interrompida)")
        self.assertFalse(fake.commits[0].require_changes)
        self.assertEqual(fake.calls.count("create_sandbox"), fake.calls.count("kill_sandbox"))
        self.assertLess(fake.calls.index("stop_session"), fake.calls.index("commit_implementation"))
        self.assertEqual(fake.comments, [])

    async def test_fix_heartbeat_timeout_does_not_count_attempt(self) -> None:
        fake = FakeActivities(red_runs=1, hang_fix_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("implement_fix"), 2)
        self.assertEqual(fake.calls.count("analyze_failure"), 1)
        self.assertIn(
            "wip: correção (tentativa 1) de ENG-12 (sessão interrompida)",
            [c.message for c in fake.commits],
        )

    async def test_analysis_heartbeat_timeout_repeats_without_checkpoint(self) -> None:
        fake = FakeActivities(red_runs=1, hang_analysis_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("analyze_failure"), 2)
        self.assertEqual(fake.analyze_requests[1].attempts, ())
        self.assertNotIn("stop_session", fake.calls)

    async def test_tests_heartbeat_timeout_checkpoints_session_work(self) -> None:
        fake = FakeActivities(hang_tests_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("implement_plan"), 2)
        self.assertEqual(fake.commits[0].base_sha, "sha-1")
        self.assertIn("sessão interrompida", fake.commits[0].message)

    async def test_worker_shutdown_error_repeats_session(self) -> None:
        fake = FakeActivities(shutdown_implement_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.calls.count("implement_plan"), 2)
        self.assertEqual(fake.comments, [])

    async def test_asks_after_max_interruptions_and_answer_resets(self) -> None:
        fake = FakeActivities(hang_implement_times=3, answers=["tente de novo"])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.comments), 1)
        self.assertIn("interrompida 3 vezes", fake.comments[0].body)
        self.assertIn("In Progress", fake.comments[0].body)
        self.assertEqual(fake.calls.count("implement_plan"), 4)
        self.assertEqual(
            fake.implement_requests[-1].clarifications[0].question,
            "Sessão de implementação interrompida 3 vezes seguidas",
        )

    async def test_interruption_counter_is_per_session(self) -> None:
        fake = FakeActivities(red_runs=1, hang_implement_times=2, hang_fix_times=2)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.comments, [])
        self.assertEqual(fake.calls.count("implement_plan"), 3)
        self.assertEqual(fake.calls.count("implement_fix"), 3)

    async def test_stops_when_issue_leaves_during_interruption_question(self) -> None:
        fake = FakeActivities(hang_implement_times=3, stop_after_checks=0)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertNotIn("open_pull_request", fake.calls)

    async def test_dead_sandbox_skips_checkpoint_and_repeats(self) -> None:
        fake = FakeActivities(hang_implement_times=1, dead_sandbox=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertIn("stop_session", fake.calls)
        self.assertFalse(any("sessão interrompida" in c.message for c in fake.commits))

    async def test_repeat_after_checkpoint_green_without_new_diff_opens_pr(self) -> None:
        fake = FakeActivities(hang_tests_times=1, unchanged_commits={2})
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertFalse(fake.commits[1].require_changes)

    async def test_cancel_during_session_is_not_an_interruption(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="implement_plan")
            async def implement_plan(self, request: ImplementRequest) -> SessionResult:
                self.calls.append("implement_plan")
                await heartbeat_until_cancelled(started)
                return SessionResult("Implementado.")

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertNotIn("stop_session", fake.calls)
        self.assertEqual(fake.calls.count("implement_plan"), 1)
        self.assertNotIn("commit_implementation", fake.calls)

    async def test_new_interruption_reason_with_wait_needs_no_call_site_change(self) -> None:
        fake_policy = InterruptionPolicy(
            "fake_limit",
            "a conta bateu o limite",
            detect=lambda e: isinstance(e.cause, ApplicationError) and e.cause.type == "FakeLimit",
            wait=lambda e, now: timedelta(hours=5),
            notice=lambda e, at, stage, now: "Esperando o reset do limite.",
            counter="fake_limit",
            limit=10,
        )
        fake = FakeActivities(limit_implement_times=1)
        with mock.patch.object(
            interruptions, "INTERRUPTION_POLICIES", (*INTERRUPTION_POLICIES, fake_policy)
        ):
            result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertGreaterEqual(
            fake.implement_times[1] - fake.implement_times[0], timedelta(hours=5)
        )
        self.assertIn("Esperando o reset do limite.", fake.comments[0].body)


    async def test_usage_limit_waits_reset_and_resumes(self) -> None:
        fake = FakeActivities(
            usage_limit_implement_times=1, usage_limit_resets_in=timedelta(hours=3)
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertGreaterEqual(
            # `resets_at` é epoch inteiro: até 1 s antes do agora + 3 h do fake.
            fake.implement_times[1] - fake.implement_times[0],
            timedelta(hours=3, minutes=2, seconds=-1),
        )
        notices = [c for c in fake.comments if "limite de uso atingido" in c.body]
        self.assertEqual(len(notices), 1)
        self.assertIn("Para parar, mova a issue para fora de In Progress", notices[0].body)
        self.assertIn("Retomo sozinho", notices[0].body)

    async def test_usage_limit_wait_publishes_interruption_activity(self) -> None:
        fake = FakeActivities(
            usage_limit_implement_times=1, usage_limit_resets_in=timedelta(hours=3)
        )
        fake.watch_polls = True
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        assert fake.poll_attributes is not None
        self.assertEqual(
            fake.poll_attributes.get(issue_state.ACTIVITY), issue_state.ACTIVITY_INTERRUPTION_WAIT
        )
        self.assertIs(fake.poll_attributes.get(issue_state.WAITING), False)

    async def test_usage_limit_checkpoints_session_work(self) -> None:
        fake = FakeActivities(
            usage_limit_implement_times=1, usage_limit_resets_in=timedelta(hours=1)
        )
        await self.run_workflow(fake)
        self.assertIn("wip: implementação de ENG-12 (sessão interrompida)", fake.commit_messages)

    async def test_usage_limit_in_fix_loop_does_not_count_attempt(self) -> None:
        fake = FakeActivities(
            red_runs=1, usage_limit_fix_times=2, usage_limit_resets_in=timedelta(hours=1)
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.analyze_requests), 1)
        self.assertEqual(len(fake.fix_requests), 3)
        self.assertEqual(len({r.analysis for r in fake.fix_requests}), 1)
        self.assertFalse(any("implement_fix falhou" in c.body for c in fake.comments))
        self.assertIn(
            "wip: correção (tentativa 1) de ENG-12 (sessão interrompida)", fake.commit_messages
        )

    async def test_stops_when_issue_leaves_during_usage_limit_wait(self) -> None:
        fake = FakeActivities(
            usage_limit_implement_times=1,
            usage_limit_resets_in=timedelta(hours=5),
            stop_after_checks=0,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertEqual(len(fake.implement_times), 1)
        self.assertEqual(fake.sandboxes_created, 1)

    async def test_stops_when_issue_leaves_during_short_usage_limit_wait(self) -> None:
        # Espera menor que ANSWER_POLL_INTERVAL: confere o status no fim, antes do sandbox novo.
        fake = FakeActivities(
            usage_limit_implement_times=1,
            usage_limit_resets_in=timedelta(minutes=40),
            stop_after_checks=0,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertEqual(fake.sandboxes_created, 1)

    async def test_asks_after_max_usage_limit_waits(self) -> None:
        fake = FakeActivities(
            usage_limit_implement_times=4,
            usage_limit_resets_in=timedelta(hours=1),
            answers=["pode seguir"],
        )
        result = await self.run_workflow(fake)
        # A resposta não tira o limite: a próxima tentativa (create_sandbox) pausa até o reset.
        self.assertEqual(
            len([c for c in fake.comments if "limite de uso atingido" in c.body]), 4
        )
        self.assertTrue(any("interrompida 4 vezes seguidas" in c.body for c in fake.comments))
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.implement_times), 5)

    async def test_conflict_session_usage_limit_waits_instead_of_asking(self) -> None:
        fake = FakeActivities(
            resolve_usage_limit_times=1, usage_limit_resets_in=timedelta(hours=1)
        )
        fake.syncs = [SyncResult("conflict", "main")]
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertFalse(any("Não consegui atualizar" in c.body for c in fake.comments))
        self.assertEqual(len(fake.conflict_requests), 2)
        notices = [c for c in fake.comments if "limite de uso atingido" in c.body]
        self.assertEqual(len(notices), 1)
        self.assertIn("sessão de resolução de conflito", notices[0].body)
        self.assertNotIn("stop_session", fake.calls)  # merge pela metade não vai para a branch

    async def test_each_wait_posts_one_notice_with_distinct_id(self) -> None:
        fake = FakeActivities(
            usage_limit_implement_times=2, usage_limit_resets_in=timedelta(hours=1)
        )
        await self.run_workflow(fake)
        ids = [c.comment_id for c in fake.comments if "limite de uso atingido" in c.body]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    async def test_usage_limit_without_reset_time_waits_credit_interval(self) -> None:
        fake = FakeActivities(usage_limit_implement_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        waited = fake.implement_times[1] - fake.implement_times[0]
        self.assertGreaterEqual(waited, CREDIT_RETRY_INTERVAL)
        self.assertLess(waited, CREDIT_RETRY_INTERVAL + timedelta(minutes=1))
        self.assertTrue(any("e a cada 30 min" in c.body for c in fake.comments))

    def limit_notices(self, fake: FakeActivities) -> list[CommentRequest]:
        return [c for c in fake.comments if "limite de uso atingido" in c.body]

    async def test_failover_reruns_session_on_fallback_and_keeps_it(self) -> None:
        fake = FakeActivities(
            config=("claude", "codex", True),
            usage_limit_implement_times=1,
            usage_limit_resets_in=timedelta(hours=3),
            red_runs=1,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.providers_used, ["claude", "codex", "codex", "codex"])
        self.assertEqual(self.limit_notices(fake), [])
        self.assertEqual(
            fake.commit_messages.count("wip: implementação de ENG-12 (sessão interrompida)"), 1
        )
        self.assertEqual(len(fake.analyze_requests), 1)
        self.assertEqual(len(fake.fix_requests), 1)
        self.assertLess(fake.implement_times[1] - fake.implement_times[0], timedelta(minutes=1))
        (request,) = fake.availability_requests
        self.assertEqual((request.failed_provider, request.failed_reason), ("claude", "five_hour"))

    async def test_unrecorded_limit_does_not_loop_failover_without_waiting(self) -> None:
        # O banco não gravou o limite: a sessão seguinte volta ao claude. A segunda falha
        # seguida no mesmo provedor espera o reset dele em vez de repetir sem parar.
        fake = FakeActivities(
            config=("claude", "codex", True),
            usage_limit_implement_times=2,
            usage_limit_resets_in=timedelta(hours=1),
        )
        fake.record_limits = False
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.providers_used, ["claude", "claude", "claude"])
        self.assertGreaterEqual(
            fake.implement_times[2] - fake.implement_times[1],
            timedelta(hours=1, minutes=2, seconds=-1),
        )
        self.assertEqual(len(self.limit_notices(fake)), 1)

    async def test_non_limit_error_does_not_fail_over(self) -> None:
        fake = FakeActivities(config=("claude", "codex", True), red_runs=1, fail_fix_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.availability_requests, [])
        self.assertEqual(set(fake.providers_used), {"claude"})
        self.assertEqual(len(fake.fix_requests), 2)

    async def test_failover_off_pauses_until_reset_then_reruns_on_primary(self) -> None:
        fake = FakeActivities(
            config=("claude", "codex", False),
            usage_limit_implement_times=1,
            usage_limit_resets_in=timedelta(hours=3),
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.providers_used, ["claude", "claude"])
        self.assertGreaterEqual(
            fake.implement_times[1] - fake.implement_times[0],
            timedelta(hours=3, minutes=2, seconds=-1),
        )
        self.assertEqual(len(self.limit_notices(fake)), 1)

    async def test_both_limited_pause_until_first_back(self) -> None:
        fake = FakeActivities(
            config=("claude", "codex", True),
            limited={"claude": timedelta(hours=5), "codex": timedelta(hours=1)},
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.providers_used, ["codex"])
        (notice,) = self.limit_notices(fake)
        self.assertIn("Nenhum provedor configurado tem crédito agora (Claude Code, Codex)", notice.body)
        self.assertIn("Retomo sozinho", notice.body)
        # Pausou ~1 h (o reset do codex), não as 5 h do claude.
        (request,) = fake.availability_requests
        self.assertEqual(request.failed_provider, "claude")
        self.assertEqual(fake.calls.count("create_sandbox"), 2)

    async def test_stops_when_issue_leaves_during_provider_pause(self) -> None:
        fake = FakeActivities(
            config=("claude", "codex", True),
            limited={"claude": timedelta(hours=5), "codex": timedelta(hours=4)},
            stop_after_checks=0,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertEqual(fake.providers_used, [])

    async def test_failover_in_fix_loop_counts_no_attempt(self) -> None:
        fake = FakeActivities(
            config=("claude", "codex", True),
            red_runs=1,
            usage_limit_fix_times=1,
            usage_limit_resets_in=timedelta(hours=1),
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(len(fake.analyze_requests), 1)
        self.assertEqual(len(fake.fix_requests), 2)
        self.assertEqual(fake.providers_used, ["claude", "claude", "claude", "codex"])
        self.assertEqual(self.limit_notices(fake), [])

    async def test_credit_without_reset_retries_at_fixed_interval_without_asking(self) -> None:
        fake = FakeActivities(usage_limit_implement_times=5)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertFalse(any("precisa de uma decisão" in c.body for c in fake.comments))
        (notice,) = self.limit_notices(fake)
        self.assertIn("e a cada 30 min", notice.body)
        self.assertEqual(len(fake.implement_times), 6)
        for before, after in zip(fake.implement_times, fake.implement_times[1:]):
            self.assertGreaterEqual(after - before, timedelta(minutes=30))
            self.assertLess(after - before, timedelta(minutes=31))

    async def test_no_eligible_provider_at_create_sandbox_pauses(self) -> None:
        fake = FakeActivities(limited={"claude": timedelta(hours=2)})
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "pr_opened")
        self.assertEqual(fake.providers_used, ["claude"])
        self.assertEqual(len(self.limit_notices(fake)), 1)
        self.assertEqual(fake.calls.count("create_sandbox"), 2)
        self.assertEqual(fake.commit_messages, ["feat: implementa ENG-12"])

    async def cancel_workflow(
        self, fake: FakeActivities, started: asyncio.Event
    ) -> WorkflowFailureError:
        task_queue = f"test-{uuid.uuid4()}"
        async with self.isolated_client() as client:
            fake.client = client
            async with Worker(
                client,
                task_queue=task_queue,
                workflows=[ImplementIssueWorkflow],
                activities=activities(fake),
            ):
                return await cancel_after(
                    client,
                    ImplementIssueWorkflow.run,
                    ISSUE,
                    f"implement-issue-{uuid.uuid4()}",
                    task_queue,
                    started,
                )

    async def wait_for_waiting(self, handle: WorkflowHandle) -> TypedSearchAttributes:
        """Espera a workflow publicar FactoryWaiting=True (depois do post e do evento)."""
        for _ in range(200):
            attrs = (await handle.describe()).typed_search_attributes
            if attrs.get(issue_state.WAITING) is True:
                return attrs
            await asyncio.sleep(0.05)
        self.fail("a workflow não publicou FactoryWaiting=True")

    async def stop_while_waiting(self, signal: str | None) -> TypedSearchAttributes:
        """Workflow esperando resposta: sinaliza `stop_requested` (se houver) e cancela."""
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="post_comment")
            async def post_comment(self, request: CommentRequest) -> str:
                self.calls.append("post_comment")
                started.set()
                return request.comment_id

        fake = Fake(red_runs=1, analyses=[FixAnalysis("causa", question="Qual banco?")])
        task_queue = f"test-{uuid.uuid4()}"
        async with self.isolated_client() as client:
            fake.client = client
            async with Worker(
                client,
                task_queue=task_queue,
                workflows=[ImplementIssueWorkflow],
                activities=activities(fake),
            ):
                handle = await client.start_workflow(
                    ImplementIssueWorkflow.run,
                    ISSUE,
                    id=f"implement-issue-{uuid.uuid4()}",
                    task_queue=task_queue,
                )
                await asyncio.wait_for(started.wait(), timeout=30)
                waiting = await self.wait_for_waiting(handle)
                self.assertEqual(waiting.get(issue_state.WAITING_REASON), "decision")
                if signal is not None:
                    await handle.signal("stop_requested", signal)
                await handle.cancel()
                with self.assertRaises(WorkflowFailureError):
                    await handle.result()
                return (await handle.describe()).typed_search_attributes

    async def test_pause_signal_before_cancel_publishes_paused(self) -> None:
        attrs = await self.stop_while_waiting("paused")
        self.assertEqual(attrs.get(issue_state.OUTCOME), "paused")
        self.assertIs(attrs.get(issue_state.WAITING), False)
        self.assertIsNone(attrs.get(issue_state.WAITING_REASON))

    async def test_cancel_without_signal_publishes_canceled(self) -> None:
        attrs = await self.stop_while_waiting(None)
        self.assertEqual(attrs.get(issue_state.OUTCOME), "canceled")

    async def test_cancel_during_session_kills_sandbox(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="implement_plan")
            async def implement_plan(self, request: ImplementRequest) -> SessionResult:
                self.calls.append("implement_plan")
                await heartbeat_until_cancelled(started)
                return SessionResult("Implementado.")

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.calls[-2:], ["implement_plan", "kill_sandbox"])
        self.assertNotIn("commit_implementation", fake.calls)
        self.assertNotIn("open_pull_request", fake.calls)
        self.assertNotIn("move_issue:In Review", fake.calls)

    async def test_cancel_while_waiting_answer(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="post_comment")
            async def post_comment(self, request: CommentRequest) -> str:
                self.calls.append("post_comment")
                started.set()
                return request.comment_id

        fake = Fake(red_runs=1, analyses=[FixAnalysis("causa", question="Qual banco?")])
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.calls[-1], "post_comment")
        self.assertEqual(fake.calls.count("analyze_failure"), 1)
        self.assertNotIn("implement_fix", fake.calls)

    async def test_cancelled_workflow_records_no_failure(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="record_event")
            async def record_event(self, event: ExecutionEvent) -> None:
                self.events.append(event)
                # Cancela só depois de a pergunta estar gravada.
                if event.kind == "question":
                    started.set()

        fake = Fake(red_runs=1, analyses=[FixAnalysis("causa", question="Qual banco?")])
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual([e.kind for e in fake.events if e.kind == "question"], ["question"])
        self.assertNotIn("failure", [e.kind for e in fake.events])

    async def test_cancel_waits_for_commit_to_finish(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            finished = False

            @activity.defn(name="commit_implementation")
            async def commit_implementation(self, request: CommitImplementationRequest) -> str:
                self.calls.append("commit_implementation")
                started.set()
                # Sem heartbeat: a activity não fica sabendo do cancelamento e termina o push.
                await asyncio.sleep(0.5)
                self.finished = True
                return f"{request.base_sha}-new"

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertTrue(fake.finished)
        self.assertEqual(fake.calls[-2:], ["commit_implementation", "kill_sandbox"])
        self.assertNotIn("open_pull_request", fake.calls)
        self.assertNotIn("move_issue:In Review", fake.calls)


    async def test_cancel_during_failing_checkpoint_commit_is_not_lost(self) -> None:
        started = asyncio.Event()

        class Fake(FakeActivities):
            @activity.defn(name="commit_implementation")
            async def commit_implementation(self, request: CommitImplementationRequest) -> str:
                if len(self.commits) == 1:
                    # Checkpoint da correção que falhou: cancelado no meio, depois falha o push.
                    self.calls.append("commit_implementation")
                    self.commits.append(request)
                    started.set()
                    await asyncio.sleep(0.5)
                    raise ApplicationError("push falhou", non_retryable=True)
                return await super().commit_implementation(request)

        fake = Fake(red_runs=1, fail_fix_times=1)
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(
            fake.calls[-3:], ["implement_fix", "commit_implementation", "kill_sandbox"]
        )
        self.assertEqual(fake.calls.count("analyze_failure"), 1)
        self.assertEqual(fake.calls.count("implement_fix"), 1)
        self.assertNotIn("open_pull_request", fake.calls)


DENIED = Denial("Edit", ".claude/commands/x.md")


if __name__ == "__main__":
    unittest.main()
