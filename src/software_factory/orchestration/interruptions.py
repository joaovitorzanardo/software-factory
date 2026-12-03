"""Interrupção de sessão: uma sessão de IA que parou por causa externa, não por falha dela.

Hoje são duas causas: a queda do worker (o heartbeat da activity para e o Temporal a encerra
com `TimeoutType.HEARTBEAT`) e a parada planejada (SIGTERM: a activity faz o checkpoint e
termina com `ApplicationError(type=SESSION_INTERRUPTED)`). Uma interrupção não é tentativa: o
`SessionWorkflow` faz o checkpoint, espera o que a política mandar e repete a sessão num sandbox
novo.

`execute_session` roda a activity de sessão e transforma o `ActivityError` de uma interrupção em
`SessionInterruption`. Um motivo novo (PER-20, reset do limite da conta) é só uma
`InterruptionPolicy` a mais em `INTERRUPTION_POLICIES`, sem mudar os pontos de chamada.

Importado pelo sandbox do workflow (`sessions.py`) com `imports_passed_through`: não faz I/O."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, TypeVar

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutError, TimeoutType

from software_factory.orchestration.cancellation import is_cancellation

T = TypeVar("T")

SESSION_INTERRUPTED = "SessionInterrupted"
MAX_INTERRUPTIONS = 3
SESSION_HEARTBEAT_TIMEOUT = timedelta(minutes=2)


def _no_wait(_: ActivityError | None) -> timedelta:
    return timedelta(0)


@dataclass(frozen=True)
class InterruptionPolicy:
    """Como reconhecer e tratar um motivo de interrupção.

    `label` é a causa em texto curto, para as mensagens. `wait` é quanto esperar antes de
    repetir; `notice`, se houver, vira um comentário no Linear (sem esperar resposta). Políticas
    com o mesmo `counter` somam interrupções seguidas; em `limit`, o workflow pergunta antes de
    repetir."""

    name: str
    label: str
    detect: Callable[[ActivityError], bool]
    wait: Callable[[ActivityError], timedelta] = _no_wait
    notice: Callable[[ActivityError], str] | None = None
    counter: str = "worker"
    limit: int = MAX_INTERRUPTIONS


def _is_heartbeat_timeout(error: ActivityError) -> bool:
    cause = error.cause
    return isinstance(cause, TimeoutError) and cause.type == TimeoutType.HEARTBEAT


def _is_session_interrupted(error: ActivityError) -> bool:
    cause = error.cause
    return isinstance(cause, ApplicationError) and cause.type == SESSION_INTERRUPTED


WORKER_DOWN = InterruptionPolicy(
    "worker_down", "o worker caiu ou reiniciou", detect=_is_heartbeat_timeout
)
WORKER_SHUTDOWN = InterruptionPolicy(
    "worker_shutdown", "o worker foi desligado", detect=_is_session_interrupted
)

INTERRUPTION_POLICIES: tuple[InterruptionPolicy, ...] = (WORKER_DOWN, WORKER_SHUTDOWN)


class SessionInterruption(ApplicationError):
    """A sessão foi interrompida por `policy`; `error` é o `ActivityError` original.

    É `ApplicationError`, não `ActivityError`: os `except ActivityError` atuais não a engolem e,
    se escapar sem tratamento, falha o workflow em vez de repetir a workflow task."""

    def __init__(self, policy: InterruptionPolicy, error: ActivityError) -> None:
        super().__init__(
            f"sessão interrompida: {policy.label}", type="SessionInterruption", non_retryable=True
        )
        self.policy = policy
        self.error = error


def classify(
    error: ActivityError, policies: Sequence[InterruptionPolicy] | None = None
) -> InterruptionPolicy | None:
    """A política que reconhece `error`, ou None (falha comum). Cancelamento nunca é
    interrupção."""
    if is_cancellation(error):
        return None
    for policy in INTERRUPTION_POLICIES if policies is None else policies:
        if policy.detect(error):
            return policy
    return None


async def execute_session(
    activity: str,
    arg: Any,
    *,
    result_type: type[T],
    start_to_close_timeout: timedelta,
    heartbeat_timeout: timedelta | None = None,
) -> T:
    """`workflow.execute_activity` de uma sessão, sem retry; interrupção vira
    `SessionInterruption`, qualquer outra falha re-levanta o `ActivityError`."""
    try:
        return await workflow.execute_activity(
            activity,
            arg,
            result_type=result_type,
            start_to_close_timeout=start_to_close_timeout,
            heartbeat_timeout=heartbeat_timeout or SESSION_HEARTBEAT_TIMEOUT,
            retry_policy=RetryPolicy(maximum_attempts=1),
        )
    except ActivityError as error:
        policy = classify(error)
        if policy is None:
            raise
        raise SessionInterruption(policy, error) from error


def session_interrupted_error() -> ApplicationError:
    """O erro com que uma activity de sessão termina quando o worker desliga."""
    return ApplicationError(
        "sessão interrompida: o worker está desligando",
        type=SESSION_INTERRUPTED,
        non_retryable=True,
    )
