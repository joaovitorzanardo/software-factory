from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import PendingIssue, UnblockInput, UnblockResult
    from software_factory.orchestration.reconcile_workflow import start_missed

UNBLOCK_WORKFLOW_PREFIX = "unblock-dependents"


@workflow.defn
class UnblockDependentsWorkflow:
    """Inicia o planejamento das issues desbloqueadas pela conclusão de `issue_id`.

    Reusa `start_missed_workflow`: o gatilho do plano inclui o `completedAt` do bloqueador, então
    um run bloqueado anterior não conta como consumido. O desbloqueio compara com o `completedAt`
    exato (`skew_tolerance=False`, sem `CLOCK_SKEW_TOLERANCE`); só a reconciliação do startup
    tolera diferença de relógio."""

    @workflow.run
    async def run(self, request: UnblockInput) -> UnblockResult:
        pendings: list[PendingIssue] = await workflow.execute_activity(
            "list_unblocked_dependents",
            request,
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=RetryPolicy(maximum_attempts=5),
            result_type=list[PendingIssue],
        )
        result = await start_missed(pendings)
        workflow.logger.info(
            "desbloqueio de %s: %d iniciados, %d pulados",
            request.issue_id,
            len(result.started),
            result.skipped,
        )
        return UnblockResult(started=result.started, skipped=result.skipped)
