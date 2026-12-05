import asyncio
import logging
from typing import Any

from temporalio import activity
from temporalio.api.enums.v1 import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode

from software_factory.orchestration.cancellation import PAUSE_WORKFLOW_PREFIX
from software_factory.orchestration.dispatch import ISSUE_WORKFLOWS, issue_workflow_id
from software_factory.orchestration.models import OUTCOME_CANCELED, OUTCOME_PAUSED

logger = logging.getLogger(__name__)

STOP_POLL_INTERVAL_S = 5
_RUNNING = WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_RUNNING


def _not_found(error: RPCError) -> bool:
    return error.status == RPCStatusCode.NOT_FOUND


class CancelActivities:
    def __init__(self, temporal: Any) -> None:
        self._temporal = temporal

    async def _is_running(self, handle: Any) -> bool:
        try:
            description = await handle.describe()
        except RPCError as error:
            if _not_found(error):
                return False
            raise
        return description.status == _RUNNING

    @activity.defn
    async def stop_issue_workflows(self, issue_id: str) -> list[str]:
        """Cancela os workflows de issue em execução e espera todos fecharem.

        Antes do cancel, o signal `stop_requested` diz ao workflow por que ele para: `paused`
        quando quem chama é a workflow de pausa (`pause-issue-*`), `canceled` nos outros casos;
        o workflow publica isso como outcome (PER-27).

        Devolve os ids cancelados (plan, implement, review). Idempotente: no retry, o que já
        fechou não está mais rodando e fica fora da lista; só a espera é refeita.
        """
        caller = activity.info().workflow_id or ""
        outcome = OUTCOME_PAUSED if caller.startswith(PAUSE_WORKFLOW_PREFIX) else OUTCOME_CANCELED
        canceled: list[tuple[str, Any]] = []
        for kind in ISSUE_WORKFLOWS:
            workflow_id = issue_workflow_id(kind, issue_id)
            handle = self._temporal.get_workflow_handle(workflow_id)
            if not await self._is_running(handle):
                continue
            try:
                await handle.signal("stop_requested", outcome)
            except RPCError as error:
                if not _not_found(error):
                    raise
                continue  # fechou sozinho entre o describe e o signal: não foi interrompido
            try:
                await handle.cancel()
            except RPCError as error:
                if not _not_found(error):
                    raise
                continue  # fechou sozinho entre o describe e o cancel: não foi interrompido
            logger.info("cancelamento pedido ao workflow %s", workflow_id)
            canceled.append((workflow_id, handle))

        while True:
            still_running = [wid for wid, handle in canceled if await self._is_running(handle)]
            if not still_running:
                break
            activity.heartbeat()
            await asyncio.sleep(STOP_POLL_INTERVAL_S)
        return [wid for wid, _ in canceled]
