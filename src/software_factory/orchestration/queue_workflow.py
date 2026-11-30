from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.dispatch import KIND_PLAN, issue_workflow_id
    from software_factory.orchestration.models import (
        STATE_IN_PLANNING,
        STATE_IN_PROGRESS,
        STATE_TODO,
        AdvanceResult,
        ClaimRepoInput,
        ClaimResult,
        MoveIssueRequest,
        PendingIssue,
        RepoHolders,
        RepoQueueRequest,
    )
    from software_factory.orchestration.repo_queue import HOLDING_STATES

CLAIM_WORKFLOW_PREFIX = "claim-repo"
ADVANCE_WORKFLOW_PREFIX = "advance-repo-queue"

# Mesmos valores de workflow.py (não importado aqui para evitar ciclo).
MOVE_ISSUE_TIMEOUT = timedelta(seconds=30)
MOVE_ISSUE_RETRY = RetryPolicy(maximum_attempts=5)
LIST_TIMEOUT = timedelta(minutes=2)
START_TIMEOUT = timedelta(minutes=1)
QUEUE_RETRY = RetryPolicy(maximum_attempts=5)
# Claim ocupado por outro run (outra issue do mesmo repo reivindicando agora): tenta de novo.
CLAIM_ATTEMPTS = 24
CLAIM_RETRY_DELAY = timedelta(seconds=5)
# Cabeça pulada porque o plan-issue dela ainda está rodando (prestes a encerrar como fila):
# espera e tenta de novo, senão o repo fica livre com a fila parada até a reconciliação.
ADVANCE_ROUNDS = 10
ADVANCE_RETRY_DELAY = timedelta(seconds=30)


def claim_workflow_id(repo: str) -> str:
    return f"{CLAIM_WORKFLOW_PREFIX}-{repo.lower()}"


@workflow.defn
class ClaimRepoWorkflow:
    """Reivindica um repo para uma issue. Um workflow por repo por vez (id `claim-repo-<repo>`,
    iniciado como filho), então a checagem dos ocupantes e o move para In Planning não correm
    em paralelo entre issues do mesmo repo. Repo ocupado e a issue num status que ocupa o repo
    (recebeu a label em In Progress, por exemplo): volta para To Do, senão contaria como
    ocupante e a fila travaria."""

    @workflow.run
    async def run(self, request: ClaimRepoInput) -> ClaimResult:
        issue = request.issue
        found: RepoHolders = await workflow.execute_activity(
            "list_repo_holders",
            RepoQueueRequest(request.repo, exclude_issue_id=issue.issue_id),
            start_to_close_timeout=LIST_TIMEOUT,
            retry_policy=QUEUE_RETRY,
            result_type=RepoHolders,
        )
        if found.holders:
            state = found.issue_state
            requeued = False
            if state and state.lower() in {s.lower() for s in HOLDING_STATES}:
                # Guarda no status lido: se a issue já mudou de status, não mexe.
                requeued = await workflow.execute_activity(
                    "move_issue",
                    MoveIssueRequest(issue.issue_id, to_state=STATE_TODO, from_state=state),
                    start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                    retry_policy=MOVE_ISSUE_RETRY,
                    result_type=bool,
                )
            return ClaimResult(claimed=False, holders=found.holders, requeued=requeued)
        moved: bool = await workflow.execute_activity(
            "move_issue",
            MoveIssueRequest(
                issue.issue_id,
                to_state=STATE_IN_PLANNING,
                from_state=STATE_TODO,
                require_states=(STATE_IN_PROGRESS,),
            ),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=bool,
        )
        return ClaimResult(claimed=True, moved=moved)


async def advance_queue(request: RepoQueueRequest) -> AdvanceResult:
    """Inicia o planejamento da cabeça da fila de cada repo livre (ou só de `request.repo`)."""
    heads: list[PendingIssue] = await workflow.execute_activity(
        "list_queue_heads",
        request,
        start_to_close_timeout=LIST_TIMEOUT,
        retry_policy=QUEUE_RETRY,
        result_type=list[PendingIssue],
    )
    started: list[str] = []
    skipped = 0
    for head in heads:
        ok: bool = await workflow.execute_activity(
            "start_plan_workflow",
            head.issue,
            start_to_close_timeout=START_TIMEOUT,
            retry_policy=QUEUE_RETRY,
            result_type=bool,
        )
        if ok:
            started.append(issue_workflow_id(KIND_PLAN, head.issue.issue_id))
        else:
            skipped += 1
    return AdvanceResult(started=started, skipped=skipped)


@workflow.defn
class AdvanceRepoQueueWorkflow:
    """Libera o repo da issue `issue_id` (que saiu de um status que o ocupa) para a próxima."""

    @workflow.run
    async def run(self, issue_id: str) -> AdvanceResult:
        repo: str | None = await workflow.execute_activity(
            "issue_repo_of",
            issue_id,
            start_to_close_timeout=LIST_TIMEOUT,
            retry_policy=QUEUE_RETRY,
            result_type=str | None,
        )
        if repo is None:
            # Issue removida ou sem repo resolvível: não dá para saber qual repo liberou.
            workflow.logger.info("fila: repo de %s não resolvido; avança todos os repos", issue_id)
            return await advance_queue(RepoQueueRequest())
        # Devolve o resultado da última rodada: `started` com o que iniciou (só a última rodada
        # inicia algo) e `skipped` com as cabeças ainda puladas ao desistir.
        result = await advance_queue(RepoQueueRequest(repo))
        for _ in range(ADVANCE_ROUNDS - 1):
            if result.started or not result.skipped:
                break
            await workflow.sleep(ADVANCE_RETRY_DELAY)
            result = await advance_queue(RepoQueueRequest(repo))
        return result
