"""Gravação de eventos da execução (PER-18), para uso dentro de workflows (sem I/O)."""

from datetime import datetime, timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, FailureError

from software_factory.orchestration.cancellation import is_cancellation

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import (
        EVENT_DETAIL_CAP,
        EVENT_TEXT_CAP,
        EventKind,
        EventLevel,
        ExecutionEvent,
    )

RECORD_TIMEOUT = timedelta(seconds=30)
RECORD_RETRY = RetryPolicy(maximum_attempts=3)


async def record_event(
    issue_id: str,
    kind: EventKind,
    level: EventLevel,
    text: str,
    *,
    workflow_id: str | None = None,
    activity: str | None = None,
    detail: str | None = None,
    reason: str | None = None,
    comment_id: str | None = None,
    expires_at: datetime | None = None,
    files: tuple[str, ...] = (),
    sha: str | None = None,
    question_key: str | None = None,
) -> str:
    """Grava um evento da execução e devolve a key (gerada antes da activity, então existe mesmo
    se a gravação falhar). Falha vira warning, nunca derruba o workflow; cancelamento propaga.

    Sem `workflow_id`, vale o do workflow atual, com o run_id atual; com `workflow_id` (evento
    sobre outro workflow, como na pausa), `run_id` fica vazio."""
    info = workflow.info()
    key = str(workflow.uuid4())
    event = ExecutionEvent(
        key=key,
        issue_id=issue_id,
        workflow_id=workflow_id or info.workflow_id,
        run_id=info.run_id if workflow_id is None else None,
        level=level,
        kind=kind,
        text=text[:EVENT_TEXT_CAP],
        created_at=workflow.now().isoformat(),
        activity=activity,
        detail=None if detail is None else detail[:EVENT_DETAIL_CAP],
        reason=reason,
        comment_id=comment_id,
        expires_at=None if expires_at is None else expires_at.isoformat(),
        files=files,
        sha=sha,
        question_key=question_key,
    )
    try:
        await workflow.execute_activity(
            "record_event",
            event,
            start_to_close_timeout=RECORD_TIMEOUT,
            retry_policy=RECORD_RETRY,
        )
    except ActivityError as error:
        if is_cancellation(error):
            raise
        workflow.logger.warning(
            "evento %s da issue %s não gravado: %s", kind, issue_id, error.cause or error
        )
    return key


async def record_failure(issue_id: str, error: BaseException) -> None:
    """Grava o evento `failure` de uma falha do workflow; não faz nada para cancelamento nem para
    exceção que não seja `FailureError` (bug: a workflow task falha e repete)."""
    if not isinstance(error, FailureError) or is_cancellation(error):
        return
    if isinstance(error, ActivityError):
        activity: str | None = error.activity_type
        text = str(error.cause or error)
    else:
        activity = None
        text = str(error)
    await record_event(
        issue_id, EventKind.FAILURE, EventLevel.ERROR, text, activity=activity
    )
