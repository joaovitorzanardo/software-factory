from temporalio import workflow

from software_factory.orchestration.cancel_workflow import (
    STOP_HEARTBEAT_TIMEOUT,
    STOP_RETRY,
    STOP_TIMEOUT,
)

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.cancellation import render_pause_comment
    from software_factory.orchestration.event_reporting import record_event
    from software_factory.orchestration.models import (
        CommentRequest,
        EventKind,
        EventLevel,
        PauseResult,
        PlanIssueInput,
    )
    from software_factory.orchestration.repo_resolution import COMMENT_RETRY, COMMENT_TIMEOUT
    from software_factory.orchestration.token_reporting import publish_token_usage


@workflow.defn
class PauseIssueWorkflow:
    """Issue pausada (PER-36): interrompe as etapas rodando e comenta na issue, sem tocar no
    GitHub (`factory/<ID>` e a PR ficam). Nada fica rodando durante a pausa: a retomada (To Do)
    lê o que existe no GitHub e despacha a etapa certa."""

    @workflow.run
    async def run(self, issue: PlanIssueInput) -> PauseResult:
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
                "Execução pausada (issue em Paused).",
                workflow_id=workflow_id,
            )
        if stopped:
            await workflow.execute_activity(
                "post_comment",
                CommentRequest(
                    issue.issue_id,
                    str(workflow.uuid4()),
                    render_pause_comment(issue.identifier, stopped),
                ),
                start_to_close_timeout=COMMENT_TIMEOUT,
                retry_policy=COMMENT_RETRY,
                result_type=str,
            )
            await publish_token_usage(issue.issue_id)
        return PauseResult(issue.identifier, tuple(stopped))
