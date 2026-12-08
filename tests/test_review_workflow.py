import asyncio
import unittest
import uuid
from datetime import timedelta
from unittest import mock

from temporalio import activity
from temporalio.client import Client, WorkflowFailureError
from temporalio.common import TypedSearchAttributes
from temporalio.exceptions import ApplicationError, CancelledError
from temporalio.worker import Worker

from software_factory.orchestration import interruptions, issue_state
from software_factory.orchestration.models import (
    ExecutionEvent,
    ConflictResolution,
    ResolveConflictsRequest,
    SyncResult,
    AnalyzeRequest,
    BranchRequest,
    CloneBranchRequest,
    CommentRequest,
    CommitImplementationRequest,
    CreateIssueRequest,
    Denial,
    FixAnalysis,
    FixRequest,
    FollowUpIssue,
    HumanAnswer,
    IssueRecordRequest,
    MergeRequest,
    MergeResult,
    MoveIssueRequest,
    PlanIssueInput,
    PR_MERGED,
    PR_OPEN,
    PullInfo,
    PullRecord,
    ReviewFinding,
    ReviewFixRequest,
    ReviewReport,
    ReviewRequest,
    RepoResolution,
    RepoTarget,
    ReviewResult,
    ReviewRound,
    RunTestsRequest,
    SessionResult,
    StageBudget,
    StageSpend,
    StageSpendRequest,
    StopSessionRequest,
    TestRunResult,
    UsageReportRequest,
)
from software_factory.orchestration.review_workflow import (
    FOLLOW_UP_TITLE_CAP,
    MAX_REVIEW_ROUNDS,
    ReviewIssueWorkflow,
    finding_key,
    format_review_summary,
    previous_reviewed_sha,
)
from software_factory.providers.base import LimitReason, usage_limit_error
from tests.provider_fakes import ProviderState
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
# Execução "travada" (sem heartbeat) por mais que o heartbeat timeout de 300 ms dos testes.
HANG_S = 3
NO_CONFIRM = RepoTarget("acme/app", "pytest", confirm_sensitive_files=False)
PULL = PullInfo(
    number=7, url=PR_URL, head_sha="head-1", base_ref="main", base_sha="a" * 40
)


def finding(decision: str, title: str = "achado", line: int | None = 3) -> ReviewFinding:
    return ReviewFinding(
        lens="correctness",
        severity="important",
        file="src/app.py",
        line=line,
        title=title,
        detail=f"detalhe de {title}",
        decision=decision,
        reason=f"motivo de {title}",
    )


APPROVED = ReviewReport("Tudo certo.", (finding("note"), finding("reject", "falso")))


async def workflow_attributes(client: Client | None) -> TypedSearchAttributes:
    """Search attributes da workflow da activity em curso."""
    assert client is not None
    handle = client.get_workflow_handle(activity.info().workflow_id)
    return (await handle.describe()).typed_search_attributes


class FakeReviewActivities(ProviderState):
    def __init__(
        self,
        reports: list[ReviewReport] | None = None,
        merges: list[MergeResult] | None = None,
        red_test_runs: tuple[int, ...] = (),
        answers: list[str] | None = None,
        stop_after_checks: int | None = None,
        pull_missing: bool = False,
        fail_review_times: int = 0,
        not_in_review: bool = False,
        fixed_head: str | None = None,
        fail_upsert: bool = False,
        repo_problem: str = "",
        review_fix_denials: list[tuple[Denial, ...]] | None = None,
        fix_denials: list[tuple[Denial, ...]] | None = None,
        unchanged_commits: set[int] | None = None,
        target: RepoTarget = None,  # type: ignore[assignment]
        hang_test_runs: tuple[int, ...] = (),
        hang_fix_times: int = 0,
        review_usage_limit_times: int = 0,
        review_fix_usage_limit_times: int = 0,
        usage_limit_resets_in: timedelta | None = None,
        hang_review_times: int = 0,
        config: tuple[str, str | None, bool] = ("claude", None, False),
        limited: dict[str, timedelta | None] | None = None,
        spends: list[StageSpend] | None = None,
        signatures: list[str] | None = None,
    ) -> None:
        self.init_providers(config, limited)
        # Assinatura de cada execução vermelha de run_tests, em ordem; esgotadas, "".
        self.signatures = list(signatures or [])
        # Gasto devolvido por cada stage_spend, em ordem; esgotados, StageSpend().
        self.spends = list(spends or [])
        self._current = "claude"
        # Primeiras execuções de review_pull / implement_review_fix que batem o limite de uso.
        self.review_usage_limit_times = review_usage_limit_times
        self.review_fix_usage_limit_times = review_fix_usage_limit_times
        self.usage_limit_resets_in = usage_limit_resets_in
        # Primeiras execuções de review_pull que ficam sem heartbeat (queda do worker).
        self.hang_review_times = hang_review_times
        # Execuções de run_tests (1, 2, ...) que ficam sem heartbeat (queda do worker).
        self.hang_test_runs = hang_test_runs
        # Primeiras execuções de implement_fix que ficam sem heartbeat.
        self.hang_fix_times = hang_fix_times
        self.repo_problem = repo_problem
        # Negativas de cada execução de implement_review_fix / implement_fix, em ordem.
        self.review_fix_denials = list(review_fix_denials or [])
        self.fix_denials = list(fix_denials or [])
        # Commits (1 = o primeiro) em que a sessão não mudou nada: devolve o base_sha.
        self.unchanged_commits = unchanged_commits or set()
        self.target = target or TARGET
        self.fail_upsert = fail_upsert
        # Head clonado sempre igual (ninguém empurrou entre as sessões).
        self.fixed_head = fixed_head
        self.not_in_review = not_in_review
        # Relatório de cada rodada; esgotados, a review aprova.
        self.reports = list(reports or [])
        self.merges = list(merges or [])
        # Execuções de run_tests (1, 2, ...) que dão vermelho; as demais dão verde.
        self.red_test_runs = red_test_runs
        self.answers = list(answers or [])
        # Checagens de In Review depois da inicial que voltam True antes de voltar False.
        self.stop_after_checks = stop_after_checks
        self.pull_missing = pull_missing
        self.fail_review_times = fail_review_times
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
        self.review_requests: list[ReviewRequest] = []
        self.fix_requests: list[ReviewFixRequest] = []
        self.issue_requests: list[CreateIssueRequest] = []
        self.merge_requests: list[MergeRequest] = []
        self.comments: list[CommentRequest] = []
        self.questions: list[CommentRequest] = []
        self.pull_requests: list[BranchRequest] = []
        self.test_requests: list[RunTestsRequest] = []
        self.review_checks = 0
        self.clones = 0
        self.test_runs = 0

    def usage_limit(self) -> ApplicationError:
        return self.hit_limit(self._current, self.usage_limit_resets_in)

    @activity.defn(name="move_issue")
    async def move_issue(self, request: MoveIssueRequest) -> bool:
        self.calls.append(f"move_issue:{request.to_state}")
        self.moves.append(request)
        if request.from_state != "In Review" or request.to_state != "In Review":
            return True
        if self.not_in_review:
            return False
        self.review_checks += 1
        if self.stop_after_checks is None or self.review_checks == 1:
            return True
        return self.review_checks - 1 <= self.stop_after_checks

    @activity.defn(name="resolve_repo")
    async def resolve_repo(self, issue: PlanIssueInput) -> RepoResolution:
        self.calls.append("resolve_repo")
        if self.repo_problem:
            return RepoResolution(problem=self.repo_problem)
        return RepoResolution(target=self.target)

    @activity.defn(name="stage_spend")
    async def stage_spend(self, request: StageSpendRequest) -> StageSpend:
        self.calls.append("stage_spend")
        return self.spends.pop(0) if self.spends else StageSpend()

    @activity.defn(name="pull_request_info")
    async def pull_request_info(self, request: BranchRequest) -> PullInfo | None:
        self.calls.append("pull_request_info")
        self.pull_requests.append(request)
        return None if self.pull_missing else PULL

    @activity.defn(name="create_sandbox")
    async def create_sandbox(self, issue_id: str) -> str:
        self.calls.append("create_sandbox")
        self.check_eligible()
        return "sbx-1"

    @activity.defn(name="clone_branch")
    async def clone_branch(self, request: CloneBranchRequest) -> str:
        self.calls.append("clone_branch")
        self.clones += 1
        return self.fixed_head or f"sha-{self.clones}"

    @activity.defn(name="review_pull")
    async def review_pull(self, request: ReviewRequest) -> ReviewReport:
        self.calls.append("review_pull")
        self._current = self.start_session()
        self.review_requests.append(request)
        if self.hang_review_times > 0:
            self.hang_review_times -= 1
            await asyncio.sleep(HANG_S)
        if self.review_usage_limit_times > 0:
            self.review_usage_limit_times -= 1
            raise self.usage_limit()
        if self.fail_review_times > 0:
            self.fail_review_times -= 1
            raise ApplicationError("review.json inválido", non_retryable=True)
        if self.reports:
            return self.reports.pop(0)
        return APPROVED

    @activity.defn(name="implement_review_fix")
    async def implement_review_fix(self, request: ReviewFixRequest) -> SessionResult:
        self.calls.append("implement_review_fix")
        self._current = self.start_session()
        self.fix_requests.append(request)
        if self.review_fix_usage_limit_times > 0:
            self.review_fix_usage_limit_times -= 1
            raise self.usage_limit()
        denied = self.review_fix_denials.pop(0) if self.review_fix_denials else ()
        return SessionResult(f"corrigi a rodada {request.round}", denied)

    @activity.defn(name="create_issue")
    async def create_issue(self, request: CreateIssueRequest) -> FollowUpIssue:
        self.calls.append("create_issue")
        self.issue_requests.append(request)
        n = len(self.issue_requests) + 100
        return FollowUpIssue(f"ENG-{n}", f"https://linear.app/acme/issue/ENG-{n}")

    @activity.defn(name="merge_pull_request")
    async def merge_pull_request(self, request: MergeRequest) -> MergeResult:
        self.calls.append("merge_pull_request")
        self.merge_requests.append(request)
        if self.merges:
            return self.merges.pop(0)
        return MergeResult(True)

    @activity.defn(name="analyze_failure")
    async def analyze_failure(self, request: AnalyzeRequest) -> FixAnalysis:
        self.calls.append("analyze_failure")
        return FixAnalysis("causa", plan="plano")

    @activity.defn(name="implement_fix")
    async def implement_fix(self, request: FixRequest) -> SessionResult:
        self.calls.append("implement_fix")
        if self.hang_fix_times > 0:
            self.hang_fix_times -= 1
            await asyncio.sleep(HANG_S)
        denied = self.fix_denials.pop(0) if self.fix_denials else ()
        return SessionResult("Corrigido.", denied)

    @activity.defn(name="post_comment")
    async def post_comment(self, request: CommentRequest) -> str:
        self.calls.append("post_comment")
        self.comments.append(request)
        if "precisa de uma decisão" in request.body:
            self.questions.append(request)
            if self.answers:
                assert self.client is not None
                handle = self.client.get_workflow_handle(activity.info().workflow_id)
                # Sinal aguardado antes de a activity terminar: sem corrida com o salto de tempo.
                await handle.signal(
                    ReviewIssueWorkflow.human_answer,
                    HumanAnswer(request.comment_id, "reply-1", self.answers.pop(0)),
                )
        return request.comment_id

    @activity.defn(name="run_tests")
    async def run_tests(self, request: RunTestsRequest) -> TestRunResult:
        self.calls.append("run_tests")
        self.test_requests.append(request)
        self.test_runs += 1
        if self.test_runs in self.hang_test_runs:
            await asyncio.sleep(HANG_S)
        if self.test_runs not in self.red_test_runs:
            return TestRunResult(passed=True, output="FAILED test_a")
        signature = self.signatures.pop(0) if self.signatures else ""
        return TestRunResult(False, "FAILED test_a", ("test_a",) if signature else (), signature)

    @activity.defn(name="commit_implementation")
    async def commit_implementation(self, request: CommitImplementationRequest) -> str:
        self.calls.append("commit_implementation")
        self.commits.append(request)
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
        self.conflict_requests.append(request)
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

    @activity.defn(name="token_usage_report")
    async def token_usage_report(self, request: UsageReportRequest) -> str:
        self.calls.append(f"token_usage_report:final={request.final}")
        return "relatório"

    @activity.defn(name="upsert_comment")
    async def upsert_comment(self, request: CommentRequest) -> str:
        self.calls.append("upsert_comment")
        if self.fail_upsert:
            raise ApplicationError("linear fora", non_retryable=True)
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


def activities(fake: FakeReviewActivities) -> list:
    return [
        fake.record_event,
        fake.record_issue,
        fake.record_pull,
        fake.resolve_repo,
        fake.move_issue,
        fake.pull_request_info,
        fake.create_sandbox,
        fake.clone_branch,
        fake.review_pull,
        fake.implement_review_fix,
        fake.create_issue,
        fake.merge_pull_request,
        fake.analyze_failure,
        fake.implement_fix,
        fake.post_comment,
        fake.run_tests,
        fake.commit_implementation,
        fake.kill_sandbox,
        fake.stop_session,
        fake.sync_branch,
        fake.resolve_conflicts,
        fake.token_usage_report,
        fake.upsert_comment,
        fake.provider_availability,
        fake.stage_spend,
    ]


class TestReviewIssueWorkflow(SharedTemporalTestCase):
    async def test_review_usage_limit_waits_and_does_not_count_round(self) -> None:
        fake = FakeReviewActivities(
            review_usage_limit_times=3, usage_limit_resets_in=timedelta(hours=1)
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 4)
        self.assertEqual(fake.questions, [])  # MAX_REVIEW_ROUNDS = 3 não disparou
        notices = [c for c in fake.comments if "limite de uso atingido" in c.body]
        self.assertEqual(len(notices), 3)
        self.assertIn("sessão de review", notices[0].body)
        self.assertNotIn("stop_session", fake.calls)  # review só lê: sem checkpoint

    async def test_review_failover_counts_no_round(self) -> None:
        fake = FakeReviewActivities(
            config=("claude", "codex", True),
            review_usage_limit_times=1,
            usage_limit_resets_in=timedelta(hours=1),
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 2)
        self.assertEqual(fake.providers_used[:2], ["claude", "codex"])
        self.assertEqual(fake.questions, [])
        self.assertFalse(any("limite de uso atingido" in c.body for c in fake.comments))

    async def test_review_fix_usage_limit_checkpoints_and_repeats(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))],
            review_fix_usage_limit_times=1,
            usage_limit_resets_in=timedelta(hours=1),
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertIn(
            "wip: correção da review 1 de ENG-12 (sessão interrompida)",
            [c.message for c in fake.commits],
        )
        self.assertEqual(len(fake.fix_requests), 2)
        self.assertFalse(any("implement_review_fix falhou" in c.message for c in fake.commits))

    async def test_review_heartbeat_timeout_repeats_review(self) -> None:
        fake = FakeReviewActivities(hang_review_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 2)
        self.assertEqual(fake.questions, [])

    async def run_workflow(self, fake: FakeReviewActivities) -> ReviewResult:
        task_queue = f"test-{uuid.uuid4()}"
        with mock.patch.object(interruptions, "SESSION_HEARTBEAT_TIMEOUT", timedelta(milliseconds=300)):
            return await self._run_workflow(fake, task_queue)

    async def _run_workflow(self, fake: FakeReviewActivities, task_queue: str) -> ReviewResult:
        fake.client = self.client
        async with Worker(
            self.client,
            task_queue=task_queue,
            workflows=[ReviewIssueWorkflow],
            activities=activities(fake),
        ):
            self.workflow_id = f"review-issue-{uuid.uuid4()}"
            return await self.client.execute_workflow(
                ReviewIssueWorkflow.run,
                ISSUE,
                id=self.workflow_id,
                task_queue=task_queue,
            )

    async def search_attributes(self) -> TypedSearchAttributes:
        handle = self.client.get_workflow_handle(self.workflow_id)
        return (await handle.describe()).typed_search_attributes

    async def test_publishes_stage_and_merged_outcome(self) -> None:
        await self.run_workflow(FakeReviewActivities())
        attrs = await self.search_attributes()
        self.assertEqual(attrs.get(issue_state.STAGE), "review")
        self.assertEqual(attrs.get(issue_state.OUTCOME), "merged")

    async def test_stopped_outcome(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Bug.", (finding("fix", "bug"),))], stop_after_checks=1
        )
        await self.run_workflow(fake)
        self.assertEqual((await self.search_attributes()).get(issue_state.OUTCOME), "stopped")

    def count(self, fake: FakeReviewActivities, name: str) -> int:
        return fake.calls.count(name)

    async def test_review_round_is_the_attempt_during_fix_loop(self) -> None:
        # Rodada 1: correção da review (verde). Rodada 2: head vermelho (teste 3) corrigido em
        # duas tentativas (testes 4 e 5). A sync da rodada 3 roda antes de publicar a rodada 3.
        seen: dict[str, int | None] = {}

        class Fake(FakeReviewActivities):
            @activity.defn(name="run_tests")
            async def run_tests(self, request: RunTestsRequest) -> TestRunResult:
                attrs = await workflow_attributes(self.client)
                seen[f"tests-{self.test_runs + 1}"] = attrs.get(issue_state.ATTEMPT)
                return await super().run_tests(request)

            @activity.defn(name="sync_branch")
            async def sync_branch(self, request: BranchRequest) -> SyncResult:
                attrs = await workflow_attributes(self.client)
                seen[f"sync-{self.calls.count('sync_branch') + 1}"] = attrs.get(
                    issue_state.ATTEMPT
                )
                return await super().sync_branch(request)

        fake = Fake(
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))], red_test_runs=(3, 4)
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "implement_fix"), 2)
        self.assertEqual(seen["tests-1"], 1)
        self.assertEqual(
            [seen["tests-3"], seen["tests-4"], seen["tests-5"], seen["sync-3"]], [2, 2, 2, 2]
        )

    async def test_sensitive_merge_question_publishes_waiting_reason(self) -> None:
        waiting: list[TypedSearchAttributes] = []

        class Fake(FakeReviewActivities):
            @activity.defn(name="move_issue")
            async def move_issue(self, request: MoveIssueRequest) -> bool:
                if self.questions and not waiting:
                    # Primeiro poll da espera: lê o estado e responde.
                    waiting.append(await workflow_attributes(self.client))
                    assert self.client is not None
                    handle = self.client.get_workflow_handle(activity.info().workflow_id)
                    await handle.signal(
                        ReviewIssueWorkflow.human_answer,
                        HumanAnswer(self.questions[-1].comment_id, "reply-1", "pode mergear"),
                    )
                return await super().move_issue(request)

        fake = Fake(reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md",))])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        (attrs,) = waiting
        self.assertIs(attrs.get(issue_state.WAITING), True)
        self.assertEqual(attrs.get(issue_state.WAITING_REASON), "sensitive_merge")
        final = await self.search_attributes()
        self.assertIs(final.get(issue_state.WAITING), False)
        self.assertIsNone(final.get(issue_state.WAITING_REASON))

    async def test_merge_records_merged_event(self) -> None:
        fake = FakeReviewActivities()
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        merged = fake.events[-1]
        self.assertEqual(merged.kind, "merged")
        self.assertEqual(merged.level, "INFO")
        self.assertIn(PR_URL, merged.text)

    async def test_records_open_pull_once_per_run(self) -> None:
        fake = FakeReviewActivities(merges=[MergeResult(False, head_changed=True)])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 2)
        opened = [m for m in fake.metadata if isinstance(m, PullRecord) and m.state == PR_OPEN]
        self.assertEqual(opened, [PullRecord(ISSUE.issue_id, PR_URL, PR_OPEN)])
        self.assertEqual(
            fake.metadata[0], IssueRecordRequest(ISSUE.issue_id, target=TARGET, started=True)
        )

    async def test_merge_records_merged_pull(self) -> None:
        fake = FakeReviewActivities(merges=[MergeResult(True, sha="abc")])
        await self.run_workflow(fake)
        self.assertEqual(
            fake.metadata,
            [
                IssueRecordRequest(ISSUE.issue_id, target=TARGET, started=True),
                PullRecord(ISSUE.issue_id, PR_URL, PR_OPEN),
                PullRecord(ISSUE.issue_id, PR_URL, PR_MERGED, "abc", "squash"),
            ],
        )

    async def test_record_metadata_failure_does_not_break_workflow(self) -> None:
        fake = FakeReviewActivities()
        fake.fail_record_metadata = True
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "merged", PR_URL))
        self.assertEqual(fake.metadata, [])

    async def test_approved_review_merges_and_moves_to_done(self) -> None:
        fake = FakeReviewActivities()
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "merged", PR_URL))
        self.assertEqual(
            fake.calls,
            [
                "move_issue:In Review",
                "resolve_repo",
                "move_issue:In Review",
                "pull_request_info",
                "sync_branch",
                "create_sandbox",
                "clone_branch",
                "run_tests",
                "review_pull",
                "kill_sandbox",
                "post_comment",
                "merge_pull_request",
                "move_issue:Done",
                "token_usage_report:final=True",
                "upsert_comment",
            ],
        )
        self.assertEqual(fake.moves[0].require_states, ("Done",))
        self.assertEqual(fake.moves[0].from_state, "In Review")
        self.assertEqual(fake.moves[-1].from_state, "In Review")
        self.assertEqual(fake.merge_requests, [MergeRequest("ENG-12", ISSUE.title, 7, "sha-1", TARGET)])
        self.assertEqual(fake.review_requests[0].base_sha, PULL.base_sha)

    async def test_budget_asks_in_review(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))],
            target=RepoTarget("acme/app", "pytest", budget=StageBudget(review_usd=5.0)),
            # Antes da 1ª review, da correção e da 2ª review.
            spends=[StageSpend(1.0), StageSpend(2.0), StageSpend(5.5)],
            answers=["pode revisar"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "merged", PR_URL))
        [question] = fake.questions
        self.assertIn("Review", question.body)
        self.assertIn("US$ 5,50", question.body)
        asked = fake.calls.index("post_comment")
        reviews = [i for i, call in enumerate(fake.calls) if call == "review_pull"]
        self.assertLess(reviews[0], asked)
        self.assertLess(asked, reviews[1])

    async def test_target_reaches_review_activities(self) -> None:
        fix = finding("fix", "bug")
        fake = FakeReviewActivities(reports=[ReviewReport("Um bug.", (fix,))])
        await self.run_workflow(fake)
        self.assertEqual(fake.pull_requests, [BranchRequest("ENG-12", TARGET)] * 2)
        # Testes antes de cada review e depois da correção.
        self.assertEqual([r.round for r in fake.test_requests], [1, 1, 2])
        self.assertEqual([r.sandbox_id for r in fake.test_requests], ["sbx-1"] * 3)
        self.assertEqual([r.target for r in fake.review_requests], [TARGET, TARGET])
        self.assertEqual([r.target for r in fake.fix_requests], [TARGET])
        self.assertEqual([c.target for c in fake.commits], [TARGET])
        self.assertEqual([m.target for m in fake.merge_requests], [TARGET])

    async def test_repo_problem_after_status_check(self) -> None:
        fake = FakeReviewActivities(repo_problem="o projeto App não tem link para um repo do GitHub")
        with self.assertRaises(WorkflowFailureError):
            await self.run_workflow(fake)
        self.assertEqual(fake.calls, ["move_issue:In Review", "resolve_repo", "post_comment"])
        self.assertIn("o projeto App não tem link", fake.comments[0].body)

    async def test_skipped_issue_does_not_resolve(self) -> None:
        fake = FakeReviewActivities(not_in_review=True)
        await self.run_workflow(fake)
        self.assertNotIn("resolve_repo", fake.calls)

    async def test_publishes_final_after_done(self) -> None:
        fake = FakeReviewActivities()
        await self.run_workflow(fake)
        self.assertEqual(
            fake.calls[-3:],
            ["move_issue:Done", "token_usage_report:final=True", "upsert_comment"],
        )
        self.assertNotIn("token_usage_report:final=False", fake.calls)

    async def test_publishes_when_stopped(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Bug.", (finding("fix", "bug"),))], stop_after_checks=1
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertEqual(
            fake.calls[-2:], ["token_usage_report:final=False", "upsert_comment"]
        )
        self.assertNotIn("token_usage_report:final=True", fake.calls)

    async def test_stopped_records_stopped_event(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Bug.", (finding("fix", "bug"),))], stop_after_checks=1
        )
        await self.run_workflow(fake)
        self.assertEqual(fake.events[-1].kind, "stopped")
        self.assertEqual(fake.events[-1].level, "INFO")
        self.assertIn("In Review", fake.events[-1].text)

    async def test_publish_failure_does_not_fail_workflow(self) -> None:
        fake = FakeReviewActivities(fail_upsert=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "merged", PR_URL))
        self.assertEqual(fake.moves[-1].to_state, "Done")

    async def test_tests_heartbeat_timeout_before_review_repeats_round_without_counting(
        self,
    ) -> None:
        fake = FakeReviewActivities(hang_test_runs=(1,))
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 1)
        self.assertEqual(self.count(fake, "run_tests"), 2)
        self.assertNotIn("stop_session", fake.calls)  # sem checkpoint na review só leitura
        self.assertEqual(fake.questions, [])

    async def test_tests_heartbeat_timeout_after_review_fix_checkpoints(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))], hang_test_runs=(2,)
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(
            [c.message for c in fake.commits],
            [
                "wip: correção da review 1 de ENG-12 (sessão interrompida)",
                "fix: review 1 de ENG-12",
            ],
        )
        self.assertEqual(self.count(fake, "implement_review_fix"), 2)
        self.assertLess(fake.calls.index("stop_session"), fake.calls.index("commit_implementation"))

    async def test_fix_loop_inside_review_survives_heartbeat_timeout(self) -> None:
        fake = FakeReviewActivities(red_test_runs=(1,), hang_fix_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "implement_fix"), 2)
        self.assertEqual(self.count(fake, "analyze_failure"), 1)
        self.assertIn(
            "wip: correção (tentativa 1) de ENG-12 (sessão interrompida)",
            [c.message for c in fake.commits],
        )

    async def test_fix_findings_trigger_fix_session_and_rereview(self) -> None:
        fix = finding("fix", "bug")
        fake = FakeReviewActivities(
            reports=[ReviewReport("Um bug.", (fix, finding("note", "nota")))]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.fix_requests), 1)
        self.assertEqual(fake.fix_requests[0].findings, (fix,))
        self.assertEqual(fake.fix_requests[0].round, 1)
        self.assertEqual([c.message for c in fake.commits], ["fix: review 1 de ENG-12"])
        self.assertFalse(fake.commits[0].require_changes)
        self.assertEqual(self.count(fake, "review_pull"), 2)
        history = fake.review_requests[1].history
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].number, 1)
        self.assertEqual(history[0].fix_notes, "corrigi a rodada 1")
        # O merge usa o sha da segunda review (sha-1 é a review, sha-2 a correção).
        self.assertEqual(fake.merge_requests[0].head_sha, "sha-3")

    async def test_review_fix_denial_asks_and_next_round_runs_one_session(self) -> None:
        fake = FakeReviewActivities(
            reports=[
                ReviewReport("Um bug.", (finding("fix", "bug"),)),
                ReviewReport("O bug segue.", (finding("fix", "bug"),)),
            ],
            review_fix_denials=[(DENIED,)],
            answers=["liberei"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        (question,) = fake.questions
        self.assertIn("correção da review 1", question.body)
        self.assertIn("`Edit` em `.claude/commands/x.md`", question.body)
        self.assertIn("fora de In Review e de volta", question.body)
        self.assertEqual(fake.commits[0].message, "wip: review 1 de ENG-12 (edição negada)")
        self.assertEqual(len(fake.fix_requests), 2)
        self.assertEqual(fake.fix_requests[1].clarifications[0].answer, "liberei")
        self.assertNotIn("analyze_failure", fake.calls)

    async def test_review_fix_red_without_changes_asks(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))],
            red_test_runs=(2,),
            unchanged_commits={1},
            answers=["olhe de novo"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        (question,) = fake.questions
        self.assertIn("não mudou nenhum arquivo", question.body)
        self.assertNotIn("analyze_failure", fake.calls)

    async def test_fix_loop_denial_during_review_asks_once_per_answer(self) -> None:
        fake = FakeReviewActivities(
            red_test_runs=(1, 2), fix_denials=[(DENIED,)], answers=["liberei"]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        (question,) = fake.questions
        self.assertIn("correção (tentativa 1)", question.body)
        self.assertEqual(self.count(fake, "analyze_failure"), 1)
        self.assertEqual(self.count(fake, "implement_fix"), 2)

    async def test_same_signature_in_review_fix_loop_asks(self) -> None:
        fake = FakeReviewActivities(
            # 1: head vermelho antes da review; 2 e 3: tentativas 1 e 2 com a mesma falha.
            red_test_runs=(1, 2, 3),
            signatures=["s0", "s1", "s1"],
            answers=["olhe o fixture"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        (question,) = fake.questions
        self.assertIn("tentativas 1 e 2", question.body)
        self.assertIn("fora de In Review", question.body)
        self.assertEqual(self.count(fake, "implement_fix"), 3)

    async def test_red_tests_after_review_fix_enter_fix_loop(self) -> None:
        fake = FakeReviewActivities(
            # 1: antes da review (verde); 2: depois da correção da review (vermelho).
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))], red_test_runs=(2,)
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        second_review = [i for i, c in enumerate(fake.calls) if c == "review_pull"][1]
        self.assertLess(fake.calls.index("analyze_failure"), second_review)
        self.assertLess(fake.calls.index("implement_fix"), second_review)
        self.assertEqual(
            fake.commits[0].message, "wip: review 1 de ENG-12 (testes vermelhos)"
        )

    async def test_red_head_is_fixed_before_review_and_merge(self) -> None:
        fake = FakeReviewActivities(red_test_runs=(1,))
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        reviews = [i for i, c in enumerate(fake.calls) if c == "review_pull"]
        self.assertEqual(len(reviews), 1)
        self.assertLess(fake.calls.index("run_tests"), fake.calls.index("analyze_failure"))
        self.assertLess(fake.calls.index("analyze_failure"), reviews[0])
        self.assertLess(fake.calls.index("implement_fix"), reviews[0])
        # A sessão vermelha não chega à review: testes, kill e o loop de correção.
        first_tests = fake.calls.index("run_tests")
        self.assertEqual(fake.calls[first_tests + 1], "kill_sandbox")
        history = fake.review_requests[0].history
        self.assertEqual(len(history), 1)
        self.assertIn("testes vermelhos", history[0].summary)
        # sha-1 vermelho, sha-2 análise, sha-3 correção: o merge é do sha-4, revisado e verde.
        self.assertEqual(fake.merge_requests, [MergeRequest("ENG-12", ISSUE.title, 7, "sha-4", TARGET)])

    async def test_red_head_never_merges_when_stopped(self) -> None:
        fake = FakeReviewActivities(red_test_runs=(1, 2, 3), stop_after_checks=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertNotIn("review_pull", fake.calls)
        self.assertNotIn("merge_pull_request", fake.calls)

    async def test_issue_findings_create_follow_up_issues_once(self) -> None:
        fake = FakeReviewActivities(
            reports=[
                ReviewReport("Dois follow-ups.", (finding("issue", "a"), finding("issue", "b")))
            ]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.issue_requests), 2)
        ids = {r.new_issue_id for r in fake.issue_requests}
        self.assertEqual(len(ids), 2)
        self.assertEqual(fake.issue_requests[0].origin_issue_id, "issue-1")
        self.assertIn("a", fake.issue_requests[0].title)
        self.assertIn(ISSUE.url, fake.issue_requests[0].description)
        self.assertIn("src/app.py:3", fake.issue_requests[0].description)
        self.assertIn("detalhe de a", fake.issue_requests[0].description)
        self.assertEqual(result.follow_ups, ("ENG-101", "ENG-102"))
        summary = fake.comments[0].body
        self.assertIn("https://linear.app/acme/issue/ENG-101", summary)
        self.assertIn("https://linear.app/acme/issue/ENG-102", summary)
        self.assertEqual(self.count(fake, "create_issue"), 2)

    async def test_issue_finding_repeated_in_later_round_is_not_recreated(self) -> None:
        follow = finding("issue", "fora do escopo")
        fake = FakeReviewActivities(
            reports=[
                ReviewReport("Follow-up e bug.", (follow, finding("fix", "bug"))),
                ReviewReport("Só o follow-up.", (follow,)),
            ]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "create_issue"), 1)
        self.assertEqual(result.follow_ups, ("ENG-101",))
        # O resumo da segunda rodada ainda leva o link da issue já criada.
        self.assertIn("https://linear.app/acme/issue/ENG-101", fake.comments[1].body)

    async def test_issue_finding_on_another_line_in_later_round_is_not_recreated(self) -> None:
        fake = FakeReviewActivities(
            reports=[
                ReviewReport(
                    "Follow-up e bug.", (finding("issue", "fora do escopo"), finding("fix", "bug"))
                ),
                # A correção deslocou o código: mesmo achado, outra linha.
                ReviewReport("Só o follow-up.", (finding("issue", "fora do escopo", line=9),)),
            ]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "create_issue"), 1)
        self.assertEqual(result.follow_ups, ("ENG-101",))

    async def test_follow_up_title_is_capped(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Título longo.", (finding("issue", "x" * 500),))]
        )
        await self.run_workflow(fake)
        self.assertEqual(len(fake.issue_requests[0].title), FOLLOW_UP_TITLE_CAP)
        self.assertTrue(fake.issue_requests[0].title.startswith("[ENG-12] xxx"))

    async def test_ask_finding_waits_for_answer_and_rereviews_with_clarification(self) -> None:
        fake = FakeReviewActivities(
            reports=[
                ReviewReport(
                    "Dúvida e bug.", (finding("ask", "qual api?"), finding("fix", "bug"))
                )
            ],
            answers=["use a v2"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.questions), 1)
        self.assertIn("detalhe de qual api?", fake.questions[0].body)
        first_comments = [i for i, c in enumerate(fake.calls) if c == "post_comment"][:2]
        second_review = [i for i, c in enumerate(fake.calls) if c == "review_pull"][1]
        self.assertLess(first_comments[1], second_review)
        self.assertNotIn("implement_review_fix", fake.calls)
        clarifications = fake.review_requests[1].clarifications
        self.assertEqual(len(clarifications), 1)
        self.assertEqual(clarifications[0].answer, "use a v2")

    async def test_several_asks_join_into_one_question(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Dúvidas.", (finding("ask", "p1"), finding("ask", "p2")))],
            answers=["ok"],
        )
        await self.run_workflow(fake)
        self.assertEqual(len(fake.questions), 1)
        self.assertIn("detalhe de p1", fake.questions[0].body)
        self.assertIn("detalhe de p2", fake.questions[0].body)

    async def test_stuck_after_max_review_rounds_asks_human(self) -> None:
        fix_report = ReviewReport("Bug de novo.", (finding("fix", "bug"),))
        fake = FakeReviewActivities(
            reports=[fix_report] * (MAX_REVIEW_ROUNDS + 1), answers=["siga"]
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.questions), 1)
        reviews = [i for i, c in enumerate(fake.calls) if c == "review_pull"]
        question_at = [
            i for i, c in enumerate(fake.calls) if c == "post_comment"
        ][MAX_REVIEW_ROUNDS]
        self.assertLess(reviews[MAX_REVIEW_ROUNDS - 1], question_at)
        self.assertLess(question_at, reviews[MAX_REVIEW_ROUNDS])
        # A resposta zera o contador: mais uma rodada de fix sem nova pergunta.
        self.assertEqual(len(fake.fix_requests), MAX_REVIEW_ROUNDS + 1)
        self.assertEqual(fake.review_requests[MAX_REVIEW_ROUNDS].clarifications[0].answer, "siga")

    async def test_sync_merge_refreshes_pull_before_review(self) -> None:
        fake = FakeReviewActivities()
        fake.syncs = [SyncResult("merged", "main", "merge-sha")]
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(
            fake.calls[3:7],
            ["pull_request_info", "sync_branch", "pull_request_info", "create_sandbox"],
        )

    async def test_stopped_while_asking_about_conflict_does_not_review(self) -> None:
        fake = FakeReviewActivities(stop_after_checks=1)
        fake.syncs = [SyncResult("conflict", "main")]
        fake.resolutions = [ConflictResolution(("a.py",), ("a.py",), None)]
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertNotIn("review_pull", fake.calls)
        self.assertNotIn("merge_pull_request", fake.calls)

    async def test_moved_out_of_in_review_stops(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Bug.", (finding("fix", "bug"),))], stop_after_checks=1
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "stopped"))
        self.assertNotIn("merge_pull_request", fake.calls)

    async def test_skips_when_not_in_review(self) -> None:
        fake = FakeReviewActivities(not_in_review=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "skipped"))
        self.assertEqual(fake.calls, ["move_issue:In Review"])

    async def test_no_open_pull_request_is_no_pr(self) -> None:
        fake = FakeReviewActivities(pull_missing=True)
        result = await self.run_workflow(fake)
        self.assertEqual(result, ReviewResult("ENG-12", "no_pr"))
        self.assertNotIn("create_sandbox", fake.calls)

    async def test_no_pr_publishes_token_usage(self) -> None:
        fake = FakeReviewActivities(pull_missing=True)
        await self.run_workflow(fake)
        self.assertEqual(
            fake.calls[-2:], ["token_usage_report:final=False", "upsert_comment"]
        )

    async def test_merge_blocked_asks_human_then_retries(self) -> None:
        fake = FakeReviewActivities(
            merges=[MergeResult(False, reason="não mergeável (dirty)"), MergeResult(True)],
            answers=["resolvi o conflito"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.questions), 1)
        self.assertIn("não mergeável (dirty)", fake.questions[0].body)
        self.assertIn(PR_URL, fake.questions[0].body)
        self.assertEqual(self.count(fake, "review_pull"), 2)
        self.assertEqual(self.count(fake, "merge_pull_request"), 2)
        self.assertLess(
            fake.calls.index("merge_pull_request"),
            [i for i, c in enumerate(fake.calls) if c == "review_pull"][1],
        )

    async def test_sensitive_files_ask_confirmation_before_merge(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md", "Makefile"))],
            answers=["pode mergear"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.questions), 1)
        body = fake.questions[0].body
        self.assertIn("CLAUDE.md", body)
        self.assertIn("Makefile", body)
        self.assertIn("sha-1", body)
        question_at = fake.calls.index("post_comment") + 1
        self.assertEqual(fake.calls[question_at], "post_comment")
        self.assertLess(question_at, fake.calls.index("merge_pull_request"))
        self.assertEqual(fake.merge_requests, [MergeRequest("ENG-12", ISSUE.title, 7, "sha-1", TARGET)])

    async def test_sensitive_merge_question_records_files_and_sha(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md", "Makefile"))],
            answers=["pode mergear"],
        )
        await self.run_workflow(fake)
        [question] = [e for e in fake.events if e.kind == "question"]
        self.assertEqual(question.reason, "sensitive_merge")
        self.assertEqual(question.files, ("CLAUDE.md", "Makefile"))
        self.assertEqual(question.sha, "sha-1")

    async def test_merge_blocked_reason(self) -> None:
        fake = FakeReviewActivities(
            merges=[MergeResult(False, reason="não mergeável (dirty)"), MergeResult(True)],
            answers=["resolvi o conflito"],
        )
        await self.run_workflow(fake)
        [question] = [e for e in fake.events if e.kind == "question"]
        self.assertEqual(question.reason, "merge_blocked")
        self.assertEqual(question.text, "Merge bloqueado: não mergeável (dirty)")

    async def test_sensitive_files_confirmed_sha_is_not_asked_again(self) -> None:
        sensitive = ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md",))
        fake = FakeReviewActivities(
            reports=[sensitive, sensitive],
            merges=[MergeResult(False, reason="não mergeável (dirty)"), MergeResult(True)],
            answers=["confirmo", "resolvi"],
            fixed_head="sha-x",
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        # Confirmação do sha-x + merge bloqueado; a segunda review do mesmo sha não pergunta.
        self.assertEqual(len(fake.questions), 2)
        self.assertIn("CLAUDE.md", fake.questions[0].body)
        self.assertIn("não mergeável", fake.questions[1].body)

    async def test_stopped_while_confirming_sensitive_files_does_not_merge(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md",))],
            stop_after_checks=1,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "stopped")
        self.assertEqual(len(fake.questions), 1)
        self.assertNotIn("merge_pull_request", fake.calls)

    async def test_sensitive_files_merge_without_confirmation_when_off(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md", "Makefile"))],
            target=NO_CONFIRM,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(fake.questions, [])
        (summary,) = fake.comments
        self.assertIn("`CLAUDE.md`", summary.body)
        self.assertIn("`Makefile`", summary.body)
        self.assertIn("sem confirmação", summary.body)
        self.assertEqual(
            fake.merge_requests, [MergeRequest("ENG-12", ISSUE.title, 7, "sha-1", NO_CONFIRM)]
        )

    async def test_summary_lists_sensitive_files_when_confirming(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md",))],
            answers=["pode"],
        )
        await self.run_workflow(fake)
        summary = next(c for c in fake.comments if "review 1" in c.body)
        self.assertIn("`CLAUDE.md`", summary.body)
        self.assertNotIn("sem confirmação", summary.body)

    async def test_sensitive_off_head_changed_still_rereviews(self) -> None:
        sensitive = ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md",))
        fake = FakeReviewActivities(
            reports=[sensitive, sensitive],
            merges=[MergeResult(False, head_changed=True)],
            target=NO_CONFIRM,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 2)
        self.assertEqual(fake.questions, [])
        self.assertEqual([m.head_sha for m in fake.merge_requests], ["sha-1", "sha-2"])

    async def test_sensitive_off_red_head_is_fixed_before_review(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Tudo certo.", (), sensitive_files=("CLAUDE.md",))],
            red_test_runs=(1,),
            target=NO_CONFIRM,
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        reviews = [i for i, c in enumerate(fake.calls) if c == "review_pull"]
        self.assertLess(fake.calls.index("implement_fix"), reviews[0])
        self.assertEqual(fake.questions, [])

    async def test_head_changed_since_review_rereviews(self) -> None:
        fake = FakeReviewActivities(merges=[MergeResult(False, head_changed=True)])
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 2)
        self.assertEqual(fake.questions, [])
        self.assertEqual(fake.merge_requests[1].head_sha, "sha-2")

    async def test_head_changed_every_time_hits_stuck_question(self) -> None:
        fake = FakeReviewActivities(
            merges=[MergeResult(False, head_changed=True)] * MAX_REVIEW_ROUNDS,
            answers=["siga"],
        )
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(len(fake.questions), 1)
        self.assertIn(f"{MAX_REVIEW_ROUNDS} rodadas", fake.questions[0].body)
        reviews = [i for i, c in enumerate(fake.calls) if c == "review_pull"]
        self.assertEqual(len(reviews), MAX_REVIEW_ROUNDS + 1)
        question_at = fake.calls.index("post_comment", reviews[MAX_REVIEW_ROUNDS - 1] + 2)
        self.assertLess(question_at, reviews[MAX_REVIEW_ROUNDS])

    async def test_later_round_gets_previous_reviewed_sha(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Um bug.", (finding("fix", "bug"),))]
        )
        await self.run_workflow(fake)
        self.assertEqual(fake.review_requests[0].previous_sha, "")
        self.assertEqual(fake.review_requests[1].previous_sha, "sha-1")
        self.assertEqual(fake.review_requests[1].history[0].reviewed_sha, "sha-1")

    async def test_failed_review_round_keeps_previous_sha(self) -> None:
        fake = FakeReviewActivities(fail_review_times=1)
        await self.run_workflow(fake)
        self.assertEqual([r.previous_sha for r in fake.review_requests[:2]], ["", ""])

    async def test_ask_round_records_reviewed_sha(self) -> None:
        fake = FakeReviewActivities(
            reports=[ReviewReport("Dúvida.", (finding("ask", "qual api?"),))],
            answers=["use a v2"],
        )
        await self.run_workflow(fake)
        self.assertEqual(fake.review_requests[1].previous_sha, "sha-1")

    def test_summary_shows_delta_scope_and_skipped_security(self) -> None:
        report = ReviewReport("s", (), delta_base="a" * 40, security_skipped=True)
        text = format_review_summary(2, report, {})
        self.assertIn("Escopo: só o delta desde `aaaaaaaaaaaa`.", text)
        self.assertIn("Lente de security pulada: o delta não toca superfície de risco.", text)
        plain = format_review_summary(2, ReviewReport("s", ()), {})
        self.assertNotIn("Escopo:", plain)
        self.assertNotIn("Lente de security pulada", plain)

    def test_previous_reviewed_sha_skips_rounds_without_sha(self) -> None:
        rounds = [ReviewRound(1, "a", reviewed_sha="x"), ReviewRound(2, "falhou")]
        self.assertEqual(previous_reviewed_sha(rounds), "x")
        self.assertEqual(previous_reviewed_sha([]), "")

    async def test_review_session_failure_counts_round_and_retries(self) -> None:
        fake = FakeReviewActivities(fail_review_times=1)
        result = await self.run_workflow(fake)
        self.assertEqual(result.outcome, "merged")
        self.assertEqual(self.count(fake, "review_pull"), 2)
        self.assertEqual(self.count(fake, "kill_sandbox"), 2)
        history = fake.review_requests[1].history
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0].summary.startswith("review falhou:"))
        self.assertEqual(self.count(fake, "merge_pull_request"), 1)


    async def cancel_workflow(
        self, fake: FakeReviewActivities, started: asyncio.Event, stop_signal: str | None = None
    ) -> WorkflowFailureError:
        """Cancela depois de `started`; guarda os search attributes finais em `cancel_attrs`."""
        task_queue = f"test-{uuid.uuid4()}"
        workflow_id = f"review-issue-{uuid.uuid4()}"
        async with self.isolated_client() as client:
            fake.client = client
            async with Worker(
                client,
                task_queue=task_queue,
                workflows=[ReviewIssueWorkflow],
                activities=activities(fake),
            ):
                error = await cancel_after(
                    client, ReviewIssueWorkflow.run, ISSUE, workflow_id, task_queue, started, stop_signal
                )
                description = await client.get_workflow_handle(workflow_id).describe()
                self.cancel_attrs = description.typed_search_attributes
                return error

    async def test_cancel_during_review_publishes_canceled(self) -> None:
        started = asyncio.Event()

        class Fake(FakeReviewActivities):
            @activity.defn(name="review_pull")
            async def review_pull(self, request: ReviewRequest) -> ReviewReport:
                await heartbeat_until_cancelled(started)
                raise AssertionError("não chega aqui")

        await self.cancel_workflow(Fake(), started, stop_signal=None)
        self.assertEqual(self.cancel_attrs.get(issue_state.OUTCOME), "canceled")
        self.assertIs(self.cancel_attrs.get(issue_state.WAITING), False)

    async def test_cancel_during_review_kills_sandbox(self) -> None:
        started = asyncio.Event()

        class Fake(FakeReviewActivities):
            @activity.defn(name="review_pull")
            async def review_pull(self, request: ReviewRequest) -> ReviewReport:
                self.calls.append("review_pull")
                await heartbeat_until_cancelled(started)
                return APPROVED

        fake = Fake()
        error = await self.cancel_workflow(fake, started)
        self.assertIsInstance(error.cause, CancelledError)
        self.assertEqual(fake.calls[-2:], ["review_pull", "kill_sandbox"])
        self.assertNotIn("merge_pull_request", fake.calls)


class TestFormatReviewSummary(unittest.TestCase):
    def test_lists_findings_and_follow_up_links(self) -> None:
        issue_finding = finding("issue", "follow")
        report = ReviewReport(
            "Resumo da rodada.", (finding("fix", "bug", line=None), issue_finding)
        )

        body = format_review_summary(
            2,
            report,
            {finding_key(issue_finding): FollowUpIssue("ENG-9", "https://linear.app/x/ENG-9")},
        )
        self.assertIn("2", body)
        self.assertIn("Resumo da rodada.", body)
        self.assertIn("`src/app.py`", body)
        self.assertIn("`src/app.py:3`", body)
        self.assertIn("motivo de bug", body)
        self.assertIn("correctness", body)
        self.assertIn("important", body)
        self.assertIn("[ENG-9](https://linear.app/x/ENG-9)", body)


DENIED = Denial("Edit", ".claude/commands/x.md")


if __name__ == "__main__":
    unittest.main()
