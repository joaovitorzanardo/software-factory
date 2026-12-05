import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import FailureError
from temporalio.workflow import ActivityCancellationType

from software_factory.orchestration.cancellation import is_cancellation, raise_if_cancelled

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.event_reporting import record_event, record_failure
    from software_factory.orchestration.issue_state import publish_outcome, publish_start
    from software_factory.orchestration.metadata_reporting import record_issue, record_pull
    from software_factory.orchestration.models import (
        OUTCOME_CANCELED,
        OUTCOME_FAILED,
        OUTCOME_NO_PLAN,
        OUTCOME_PR_OPENED,
        OUTCOME_SKIPPED,
        OUTCOME_STOPPED,
        PR_OPEN,
        STATE_IN_PLANNING,
        STATE_IN_PROGRESS,
        STATE_IN_REVIEW,
        BranchRequest,
        EventKind,
        EventLevel,
        HumanAnswer,
        ImplementResult,
        MoveIssueRequest,
        PlanIssueInput,
        PullRecord,
        PullRequestRequest,
    )
    from software_factory.orchestration.repo_resolution import resolve_target
    from software_factory.orchestration.token_usage import STAGE_IMPLEMENT
    from software_factory.orchestration.token_reporting import publish_token_usage
    from software_factory.orchestration.sessions import (  # noqa: F401 (reexportados)
        ANALYSIS_CAP,
        ANSWER_POLL_INTERVAL,
        ATTEMPTS_IN_PROMPT,
        HUMAN_ANSWER_TIMEOUT,
        MAX_FIX_ATTEMPTS,
        STATUS_CHECK_RETRY,
        STUCK_QUESTION,
        SessionWorkflow,
        failure_message,
        format_question,
        stuck_question,
    )


@workflow.defn
class ImplementIssueWorkflow(SessionWorkflow):
    """Issue em In Progress: implementa o plano de factory/<issue> num sandbox e roda os testes.
    Cada sessão (implementação, análise, correção) usa um sandbox próprio e empurra um
    checkpoint para factory/<issue>. Com testes vermelhos, entra no loop analisar → planejar →
    corrigir até ficarem verdes; decisões grandes (ou MAX_FIX_ATTEMPTS correções seguidas sem
    verde, ou duas seguidas com a mesma falha) viram pergunta no Linear, respondida na thread do comentário. Antes de implementar,
    factory/<issue> recebe um merge da branch default (conflito: sessão de resolução). Verde: abre a PR e move
    a issue para In Review. Sem plano, volta para In Planning. Issue fora de In Progress: para
    (OUTCOME_STOPPED), sem PR. Antes de cada sessão confere o orçamento da etapa (PER-49): gasto
    acima do limite vira pergunta no Linear, e cada resposta libera mais um bloco. Metadados
    (PER-26): grava projeto e issue depois de resolver o repo, e a PR aberta.

    Em falha (inclusive sem resposta em HUMAN_ANSWER_TIMEOUT) a issue fica em In Progress
    (sem compensação)."""


    @workflow.signal
    def human_answer(self, answer: HumanAnswer) -> None:
        self._receive_answer(answer)

    @workflow.signal
    def stop_requested(self, outcome: str) -> None:
        self._receive_stop(outcome)

    @workflow.run
    async def run(self, issue: PlanIssueInput) -> ImplementResult:
        publish_start(issue.identifier, STAGE_IMPLEMENT)
        try:
            result = await self._run(issue)
        except asyncio.CancelledError:
            publish_outcome(self._stop_outcome or OUTCOME_CANCELED)
            raise
        except FailureError as error:
            if is_cancellation(error):
                publish_outcome(self._stop_outcome or OUTCOME_CANCELED)
            else:
                publish_outcome(OUTCOME_FAILED)
                await record_failure(issue.issue_id, error)
            raise
        publish_outcome(result.outcome)
        await self._record_outcome(issue, result)
        return result

    async def _record_outcome(self, issue: PlanIssueInput, result: ImplementResult) -> None:
        # Parada vira evento; o EventStore fecha junto a pergunta aberta do workflow.
        if result.outcome == OUTCOME_STOPPED:
            await record_event(
                issue.issue_id,
                EventKind.STOPPED,
                EventLevel.INFO,
                f"A issue saiu de {STATE_IN_PROGRESS}; a implementação parou.",
            )

    async def _run(self, issue: PlanIssueInput) -> ImplementResult:
        # Não move nada: confirma que segue em In Progress e valida os status usados adiante.
        still_in_progress = await self._move(
            MoveIssueRequest(
                issue.issue_id,
                to_state=STATE_IN_PROGRESS,
                from_state=STATE_IN_PROGRESS,
                require_states=(STATE_IN_REVIEW, STATE_IN_PLANNING),
            )
        )
        if not still_in_progress:
            workflow.logger.info("%s saiu de %s; não implementa", issue.identifier, STATE_IN_PROGRESS)
            return ImplementResult(issue.identifier, OUTCOME_SKIPPED)
        self._target = await resolve_target(issue)
        await record_issue(issue.issue_id, target=self.target, started=True)

        # Checado antes de gastar um sandbox.
        has_plan: bool = await workflow.execute_activity(
            "plan_exists",
            BranchRequest(issue.identifier, self.target),
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
            result_type=bool,
        )
        if not has_plan:
            workflow.logger.info("%s sem plano; volta para %s", issue.identifier, STATE_IN_PLANNING)
            await self._move(
                MoveIssueRequest(
                    issue.issue_id, to_state=STATE_IN_PLANNING, from_state=STATE_IN_PROGRESS
                )
            )
            return ImplementResult(issue.identifier, OUTCOME_NO_PLAN)

        # factory/<ID> recebe a branch default antes de implementar (conflito: sessão própria).
        if await self._sync_branch(issue, STATE_IN_PROGRESS) is None:
            await publish_token_usage(issue.issue_id)
            return ImplementResult(issue.identifier, OUTCOME_STOPPED)

        outcome = await self._implement_session(issue, STATE_IN_PROGRESS, attempt=0)
        green = (
            None
            if outcome is None
            else await self._fix_until_green(issue, outcome, STATE_IN_PROGRESS)
        )
        if green is None:
            await publish_token_usage(issue.issue_id)
            return ImplementResult(issue.identifier, OUTCOME_STOPPED)

        # Verde: o commit final já foi empurrado pela última sessão.
        # Pedido de cancelamento durante a activity: qualquer desfecho (até falha) cancela.
        try:
            pr_url: str = await workflow.execute_activity(
                "open_pull_request",
                PullRequestRequest(
                    identifier=issue.identifier,
                    title=issue.title,
                    url=issue.url,
                    target=self.target,
                ),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=5),
                result_type=str,
                # Cancelado no meio: a PR aberta (ou não) é conhecida antes de o workflow fechar.
                cancellation_type=ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
            )
        finally:
            raise_if_cancelled()
        await record_pull(PullRecord(issue.issue_id, pr_url, PR_OPEN))
        await publish_token_usage(issue.issue_id)
        # Só sai de In Progress: não sobrescreve Canceled (nem outro status posto à mão).
        if not await self._move(
            MoveIssueRequest(issue.issue_id, to_state=STATE_IN_REVIEW, from_state=STATE_IN_PROGRESS)
        ):
            workflow.logger.info(
                "%s saiu de %s; PR aberta sem mover", issue.identifier, STATE_IN_PROGRESS
            )
        return ImplementResult(issue.identifier, OUTCOME_PR_OPENED, pr_url)
