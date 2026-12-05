from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.cancellation import is_cancellation, render_cancel_comment
    from software_factory.orchestration.event_reporting import record_event
    from software_factory.orchestration.metadata_reporting import record_pull
    from software_factory.orchestration.models import (
        PR_CLOSED,
        BranchRequest,
        CancelResult,
        CommentRequest,
        EventKind,
        EventLevel,
        PlanIssueInput,
        PullRecord,
        RepoResolution,
        RollbackResult,
    )
    from software_factory.orchestration.repo_resolution import (
        COMMENT_RETRY,
        COMMENT_TIMEOUT,
        RESOLVE_RETRY,
        RESOLVE_TIMEOUT,
    )
    from software_factory.orchestration.token_reporting import publish_token_usage

STOP_TIMEOUT = timedelta(minutes=15)
STOP_HEARTBEAT_TIMEOUT = timedelta(minutes=1)
STOP_RETRY = RetryPolicy(maximum_attempts=5)
ROLLBACK_TIMEOUT = timedelta(seconds=30)
ROLLBACK_RETRY = RetryPolicy(maximum_attempts=5)


def _cause(error: ActivityError) -> str:
    # Local, e não `sessions.failure_message`: importar sessions traria o resto dos workflows.
    return str(error.cause or error)[:500]


@workflow.defn
class CancelIssueWorkflow:
    """Issue cancelada: interrompe as etapas rodando, desfaz `factory/<ID>` (fecha a PR e apaga a
    branch) e comenta o resultado na issue. Metadados (PER-26): a PR fechada é gravada como
    `closed`.

    Chama `resolve_repo` direto, e não `resolve_target`: sem repo, o cancelamento não comenta
    "não sabe em qual repo trabalhar" nem falha; só relata que não limpou o repo."""

    @workflow.run
    async def run(self, issue: PlanIssueInput) -> CancelResult:
        stopped: list[str] = await workflow.execute_activity(
            "stop_issue_workflows",
            issue.issue_id,
            start_to_close_timeout=STOP_TIMEOUT,
            heartbeat_timeout=STOP_HEARTBEAT_TIMEOUT,
            retry_policy=STOP_RETRY,
            result_type=list[str],
        )
        for workflow_id in stopped:
            await record_event(
                issue.issue_id,
                EventKind.STOPPED,
                EventLevel.INFO,
                "Execução cancelada.",
                workflow_id=workflow_id,
            )
        # Depois de parar as etapas, falha em resolver o repo ou desfazer a branch não derruba o
        # workflow: vira o motivo de "Não limpei o repo" e o comentário e os tokens saem igual.
        rollback: RollbackResult | None = None
        problem = ""
        try:
            resolution: RepoResolution = await workflow.execute_activity(
                "resolve_repo",
                issue,
                start_to_close_timeout=RESOLVE_TIMEOUT,
                retry_policy=RESOLVE_RETRY,
                result_type=RepoResolution,
            )
        except ActivityError as error:
            if is_cancellation(error):
                raise
            problem = f"falha ao resolver o repo ({_cause(error)})"
        else:
            if resolution.target is not None and not resolution.problem:
                try:
                    rollback = await workflow.execute_activity(
                        "rollback_branch",
                        BranchRequest(issue.identifier, resolution.target),
                        start_to_close_timeout=ROLLBACK_TIMEOUT,
                        retry_policy=ROLLBACK_RETRY,
                        result_type=RollbackResult,
                    )
                except ActivityError as error:
                    if is_cancellation(error):
                        raise
                    problem = f"falha ao desfazer `factory/{issue.identifier}` ({_cause(error)})"
            else:
                problem = resolution.problem or "o repo da issue não foi resolvido"
        if rollback is not None and rollback.closed_pull:
            await record_pull(PullRecord(issue.issue_id, rollback.closed_pull, PR_CLOSED))
        body = render_cancel_comment(issue.identifier, stopped, rollback, problem)
        if body is not None:
            await workflow.execute_activity(
                "post_comment",
                CommentRequest(issue.issue_id, str(workflow.uuid4()), body),
                start_to_close_timeout=COMMENT_TIMEOUT,
                retry_policy=COMMENT_RETRY,
                result_type=str,
            )
        if stopped:
            await publish_token_usage(issue.issue_id)
        return CancelResult(issue.identifier, tuple(stopped), rollback, problem)
