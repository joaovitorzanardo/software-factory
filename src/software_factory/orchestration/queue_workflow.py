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
        Blocker,
        ClaimRepoInput,
        ClaimResult,
        MoveIssueRequest,
        PendingIssue,
        RepoQueueRequest,
    )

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


def claim_workflow_id(repo: str) -> str:
    return f"{CLAIM_WORKFLOW_PREFIX}-{repo.lower()}"


@workflow.defn
class ClaimRepoWorkflow:
    """Reivindica um repo para uma issue. Um workflow por repo por vez (id `claim-repo-<repo>`,
    iniciado como filho), então a checagem dos ocupantes e o move para In Planning não correm
    em paralelo entre issues do mesmo repo."""

    @workflow.run
    async def run(self, request: ClaimRepoInput) -> ClaimResult:
        issue = request.issue
        holders: list[Blocker] = await workflow.execute_activity(
            "list_repo_holders",
            RepoQueueRequest(request.repo, exclude_issue_id=issue.issue_id),
            start_to_close_timeout=LIST_TIMEOUT,
            retry_policy=QUEUE_RETRY,
            result_type=list[Blocker],
        )
        if holders:
            return ClaimResult(claimed=False, holders=tuple(holders))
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
            workflow.logger.info("fila: repo de %s não resolvido; nada a avançar", issue_id)
            return AdvanceResult(started=[], skipped=0)
        return await advance_queue(RepoQueueRequest(repo))
