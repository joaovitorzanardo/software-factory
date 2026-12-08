"""Estado da issue na UI, stepper das etapas e dica de como continuar (PER-27).

Função pura: recebe as execuções de plan/implement/review lidas do visibility do
Temporal (já convertidas por ``stage_execution``) e deriva o que a UI mostra. Sem I/O.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from temporalio.client import WorkflowExecutionStatus

from software_factory.orchestration import issue_state
from software_factory.orchestration.models import (
    OUTCOME_BLOCKED,
    OUTCOME_CANCELED,
    OUTCOME_DELIVERED,
    OUTCOME_FAILED,
    OUTCOME_MERGED,
    OUTCOME_PAUSED,
    OUTCOME_STOPPED,
    STATE_IN_PROGRESS,
    STATE_IN_REVIEW,
    STATE_TODO,
)
from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.orchestration.sessions import MAX_FIX_ATTEMPTS
from software_factory.orchestration.token_usage import (
    STAGE_IMPLEMENT,
    STAGE_PLAN,
    STAGE_REVIEW,
    stage_for_workflow,
)

STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_CANCELED = "canceled"
STATUS_TERMINATED = "terminated"
STATUS_TIMED_OUT = "timed_out"
STATUS_CONTINUED_AS_NEW = "continued_as_new"

_STATUS_NAMES: dict[WorkflowExecutionStatus, str] = {
    WorkflowExecutionStatus.RUNNING: STATUS_RUNNING,
    WorkflowExecutionStatus.COMPLETED: STATUS_COMPLETED,
    WorkflowExecutionStatus.FAILED: STATUS_FAILED,
    WorkflowExecutionStatus.CANCELED: STATUS_CANCELED,
    WorkflowExecutionStatus.TERMINATED: STATUS_TERMINATED,
    WorkflowExecutionStatus.TIMED_OUT: STATUS_TIMED_OUT,
    WorkflowExecutionStatus.CONTINUED_AS_NEW: STATUS_CONTINUED_AS_NEW,
}

STAGE_DONE = "done"
STAGE_ORDER = (STAGE_PLAN, STAGE_IMPLEMENT, STAGE_REVIEW, STAGE_DONE)

STATE_WAITING = "waiting"
STATE_RUNNING = "running"
STATE_MERGED = "merged"
STATE_STOPPED = "stopped"
STATE_FAILED = "failed"
STATE_QUEUED = "queued"
STATE_IDLE = "idle"
STATE_LEGACY = "legacy"

STEP_DONE = "done"
STEP_RUNNING = "running"
STEP_WAITING = "waiting"
STEP_FAILED = "failed"
STEP_STOPPED = "stopped"
STEP_NOT_STARTED = "not_started"

HINT_ANSWER = "answer"
HINT_AUTO = "auto"
HINT_RESUME = "resume"
HINT_RETRY = "retry"
HINT_RESTART = "restart"
HINT_NONE = "none"

TRIGGER_STATES: dict[str, str] = {
    STAGE_PLAN: STATE_TODO,
    STAGE_IMPLEMENT: STATE_IN_PROGRESS,
    STAGE_REVIEW: STATE_IN_REVIEW,
}

RETRY_HINTS: dict[str, str] = {
    stage: f"Move the issue back to {state} to retry." for stage, state in TRIGGER_STATES.items()
}
RETRY_HINT_UNKNOWN = "Check the run in Temporal before retrying."

_ATTEMPT_LIMITS: dict[str, int] = {
    STAGE_IMPLEMENT: MAX_FIX_ATTEMPTS,
    STAGE_REVIEW: MAX_REVIEW_ROUNDS,
}

_FAILED_STATUSES = (STATUS_FAILED, STATUS_TIMED_OUT)
_STOPPED_OUTCOMES = (OUTCOME_PAUSED, OUTCOME_CANCELED, OUTCOME_STOPPED)
_STOPPED_STATUSES = (STATUS_CANCELED, STATUS_TERMINATED)


@dataclass(frozen=True)
class StageExecution:
    stage: str
    status: str
    started_at: datetime
    closed_at: datetime | None = None
    published: bool = False  # tem FactoryStage
    activity: str = ""
    attempt: int | None = None
    waiting: bool = False
    waiting_reason: str = ""
    outcome: str = ""


@dataclass(frozen=True)
class Step:
    stage: str
    status: str
    duration: timedelta | None
    attempt: int | None
    attempt_limit: int | None
    started_at: datetime | None = None  # início da execução mais recente da etapa
    finished_at: datetime | None = None  # fim dela; None enquanto roda (PER-74)


@dataclass(frozen=True)
class Hint:
    action: str
    move_to: str | None = None


@dataclass(frozen=True)
class IssueView:
    state: str
    stage: str  # STAGE_* ou STAGE_DONE
    steps: tuple[Step, ...]  # 4: plan, implement, review, done
    hint: Hint
    since: datetime  # started_at da execução que decide
    temporal_status: str
    activity: str = ""
    attempt: int | None = None
    waiting_reason: str = ""
    outcome: str = ""
    published: bool = True  # a execução que decide tem FactoryStage


def stage_execution(execution: Any) -> StageExecution | None:
    """Converte uma execução do visibility; None para id que não é de etapa."""
    attributes = execution.typed_search_attributes
    published_stage = attributes.get(issue_state.STAGE)
    stage = published_stage
    if stage is None:
        found = stage_for_workflow(execution.id)
        if found is None:
            return None
        stage = found[0]
    status = (
        STATUS_RUNNING
        if execution.status is None
        else _STATUS_NAMES.get(execution.status, str(execution.status))
    )
    return StageExecution(
        stage=stage,
        status=status,
        started_at=execution.start_time,
        closed_at=execution.close_time,
        published=published_stage is not None,
        activity=attributes.get(issue_state.ACTIVITY) or "",
        attempt=attributes.get(issue_state.ATTEMPT),
        waiting=bool(attributes.get(issue_state.WAITING)),
        waiting_reason=attributes.get(issue_state.WAITING_REASON) or "",
        outcome=attributes.get(issue_state.OUTCOME) or "",
    )


def _is_failed(execution: StageExecution) -> bool:
    return execution.outcome == OUTCOME_FAILED or execution.status in _FAILED_STATUSES


def _classify(execution: StageExecution) -> tuple[str, Hint]:
    """Estado e dica da execução que decide, na ordem da tabela de regras."""
    if not execution.published:
        # Sem FactoryStage não há FactoryOutcome: só o status diz se falhou
        # (ex.: falha antes do publish_start). A etapa não foi gravada, sem move_to.
        if execution.status in _FAILED_STATUSES:
            return STATE_FAILED, Hint(HINT_RETRY)
        return STATE_LEGACY, Hint(HINT_NONE)
    if execution.status == STATUS_RUNNING:
        if execution.waiting:
            return STATE_WAITING, Hint(HINT_ANSWER)
        return STATE_RUNNING, Hint(HINT_AUTO)
    if execution.outcome in (OUTCOME_MERGED, OUTCOME_DELIVERED):
        return STATE_MERGED, Hint(HINT_NONE)
    if execution.outcome == OUTCOME_BLOCKED:
        return STATE_QUEUED, Hint(HINT_AUTO)
    trigger = TRIGGER_STATES[execution.stage]
    if _is_failed(execution):
        return STATE_FAILED, Hint(HINT_RETRY, trigger)
    if execution.outcome == OUTCOME_PAUSED:
        return STATE_STOPPED, Hint(HINT_RESUME, STATE_TODO)
    if execution.outcome == OUTCOME_CANCELED or execution.status == STATUS_CANCELED:
        return STATE_STOPPED, Hint(HINT_RESTART, STATE_TODO)
    if execution.outcome == OUTCOME_STOPPED or execution.status == STATUS_TERMINATED:
        return STATE_STOPPED, Hint(HINT_RESUME, trigger)
    return STATE_IDLE, Hint(HINT_NONE)


def _step_status(execution: StageExecution) -> str:
    if execution.status == STATUS_RUNNING:
        return STEP_WAITING if execution.waiting else STEP_RUNNING
    if execution.outcome == OUTCOME_BLOCKED:
        return STEP_NOT_STARTED
    if _is_failed(execution):
        return STEP_FAILED
    if execution.outcome in _STOPPED_OUTCOMES or execution.status in _STOPPED_STATUSES:
        return STEP_STOPPED
    return STEP_DONE


def _duration(execution: StageExecution, now: datetime) -> timedelta:
    end = now if execution.status == STATUS_RUNNING or execution.closed_at is None else (
        execution.closed_at
    )
    return end - execution.started_at


def _steps(
    executions: Sequence[StageExecution], state: str, now: datetime
) -> tuple[Step, ...]:
    latest: dict[str, StageExecution] = {}
    for execution in executions:
        current = latest.get(execution.stage)
        if current is None or execution.started_at > current.started_at:
            latest[execution.stage] = execution
    steps: list[Step] = []
    for index, stage in enumerate(STAGE_ORDER[:-1]):
        execution = latest.get(stage)
        if execution is not None:
            steps.append(
                Step(
                    stage,
                    _step_status(execution),
                    _duration(execution, now),
                    execution.attempt,
                    _ATTEMPT_LIMITS.get(stage),
                    started_at=execution.started_at,
                    finished_at=(
                        None if execution.status == STATUS_RUNNING else execution.closed_at
                    ),
                )
            )
            continue
        later = any(other in latest for other in STAGE_ORDER[index + 1 : -1])
        steps.append(
            Step(stage, STEP_DONE if later else STEP_NOT_STARTED, None, None, _ATTEMPT_LIMITS.get(stage))
        )
    steps.append(
        Step(STAGE_DONE, STEP_DONE if state == STATE_MERGED else STEP_NOT_STARTED, None, None, None)
    )
    return tuple(steps)


def derive_issue_view(executions: Sequence[StageExecution], now: datetime) -> IssueView | None:
    """A execução mais recente decide estado, etapa e dica; cada etapa tem o seu passo."""
    if not executions:
        return None
    deciding = max(executions, key=lambda execution: execution.started_at)
    state, hint = _classify(deciding)
    return IssueView(
        state=state,
        stage=STAGE_DONE if state == STATE_MERGED else deciding.stage,
        steps=_steps(executions, state, now),
        hint=hint,
        since=deciding.started_at,
        temporal_status=deciding.status,
        activity=deciding.activity,
        attempt=deciding.attempt,
        waiting_reason=deciding.waiting_reason,
        outcome=deciding.outcome,
        published=deciding.published,
    )


def retry_hint(view: IssueView | None) -> str | None:
    """Texto pronto de como retomar uma issue que falhou; None fora de falha (PER-71)."""
    if view is None or view.state != STATE_FAILED:
        return None
    if not view.published:
        return RETRY_HINT_UNKNOWN
    return RETRY_HINTS.get(view.stage, RETRY_HINT_UNKNOWN)
