"""Cancelamento de workflow: reconhecer o erro e não seguir depois de uma activity que terminou.

Sem dependências do projeto: importado por `sessions.py`, `workflow.py` e `token_reporting.py`."""

from temporalio import workflow
from temporalio.exceptions import CancelledError, is_cancelled_exception


def is_cancellation(error: BaseException) -> bool:
    """True para `asyncio.CancelledError`, `temporalio.exceptions.CancelledError` e
    `ActivityError` (ou `ChildWorkflowError`) cuja causa seja `CancelledError`."""
    return is_cancelled_exception(error)


def raise_if_cancelled() -> None:
    """Chamar dentro do workflow logo depois de uma activity com `WAIT_CANCELLATION_COMPLETED`.

    Se a activity termina com sucesso depois do pedido de cancelamento (não fez heartbeat, então
    não soube dele), o SDK devolve o resultado e o cancelamento do workflow some: o código
    seguiria em frente (abriria a PR, faria o merge...). Isto o faz valer de novo."""
    if workflow.cancellation_reason() is not None:
        raise CancelledError("workflow cancelado")
