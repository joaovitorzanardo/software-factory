"""Cancelamento de workflow: reconhecer o erro, não seguir depois de uma activity que terminou e
os comentários do cancelamento e da pausa da issue.

Importado por `sessions.py`, `workflow.py` e `token_reporting.py`, então não importa nenhum
deles. Seus únicos imports do projeto (`models.py` e `token_usage.py`) passam pelo sandbox com
`imports_passed_through`: reimportados pelo sandbox, as dataclasses viram outras classes e o
`isinstance` do conversor de dados falha (os testes do review travavam)."""

from collections.abc import Sequence

from temporalio import workflow
from temporalio.exceptions import CancelledError, is_cancelled_exception

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import RollbackResult
    from software_factory.orchestration.token_usage import STAGE_LABELS, stage_for_workflow

CANCEL_WORKFLOW_PREFIX = "cancel-issue"
PAUSE_WORKFLOW_PREFIX = "pause-issue"


def is_cancellation(error: BaseException) -> bool:
    """True para `asyncio.CancelledError`, `temporalio.exceptions.CancelledError` e
    `ActivityError` (ou `ChildWorkflowError`) cuja causa seja `CancelledError`."""
    return is_cancelled_exception(error)


def raise_if_cancelled() -> None:
    """Chamar no `finally` de uma activity com `WAIT_CANCELLATION_COMPLETED`.

    Se a activity termina depois do pedido de cancelamento (não fez heartbeat, então não soube
    dele), o SDK devolve o resultado, ou a falha, e o cancelamento do workflow some: o código
    seguiria em frente (abriria a PR, faria o merge, contaria a falha como tentativa...). No
    `finally`, isto o faz valer de novo em qualquer desfecho."""
    if workflow.cancellation_reason() is not None:
        raise CancelledError("workflow cancelado")


def _stage_label(workflow_id: str) -> str:
    """Rótulo da etapa (Planejamento, Implementação, Review); o id cru se não for de etapa."""
    stage = stage_for_workflow(workflow_id)
    return STAGE_LABELS[stage[0]] if stage else workflow_id


def render_cancel_comment(
    identifier: str,
    stopped: Sequence[str],
    rollback: RollbackResult | None,
    problem: str,
) -> str | None:
    """Comentário do cancelamento; None quando não há nada a relatar."""
    if not stopped and (rollback is None or not rollback.changed):
        return None
    lines = [f"**software-factory cancelou a execução de {identifier}.**", ""]
    if stopped:
        lines.append(f"- Etapas interrompidas: {', '.join(map(_stage_label, stopped))}")
    else:
        lines.append("- Nenhuma etapa estava rodando.")
    if rollback is not None:
        if rollback.closed_pull:
            lines.append(f"- PR fechada: {rollback.closed_pull}")
        if rollback.merged_pull:
            lines.append(
                f"- A PR {rollback.merged_pull} já tinha sido mergeada: "
                "a branch default **não** foi revertida."
            )
        if rollback.branch_deleted:
            lines.append(f"- Branch `factory/{identifier}` apagada.")
    if problem:
        lines.append(f"- Não limpei o repo: {problem}")
    return "\n".join(lines)


def render_pause_comment(identifier: str, stopped: Sequence[str]) -> str:
    """Comentário da pausa; só é postado quando alguma etapa foi interrompida."""
    return "\n".join(
        [
            f"**software-factory pausou a execução de {identifier}.**",
            "",
            f"- Etapas interrompidas: {', '.join(map(_stage_label, stopped))}",
            f"- `factory/{identifier}` e a PR (se havia) foram mantidas; vale o último "
            "checkpoint empurrado.",
            "- Pergunta pendente, se havia, foi descartada.",
            "- Para retomar, mova a issue para To Do: ela segue da etapa em que parou.",
        ]
    )
