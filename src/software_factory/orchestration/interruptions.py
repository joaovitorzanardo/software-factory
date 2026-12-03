"""Interrupção de sessão: uma sessão de IA que parou por causa externa, não por falha dela.

Hoje são três causas: a queda do worker (o heartbeat da activity para e o Temporal a encerra
com `TimeoutType.HEARTBEAT`), a parada planejada (SIGTERM: a activity faz o checkpoint e
termina com `ApplicationError(type=SESSION_INTERRUPTED)`) e o limite de uso da conta do provedor
(`ApplicationError(type=PROVIDER_USAGE_LIMIT)`, de qualquer provedor: espera até o reset). Uma
interrupção não é tentativa: o `SessionWorkflow` faz o checkpoint, espera o que a política
mandar e repete a sessão num sandbox novo.

`execute_session` roda a activity de sessão e transforma o `ActivityError` de uma interrupção em
`SessionInterruption`. Um motivo novo é só uma `InterruptionPolicy` a mais em
`INTERRUPTION_POLICIES`, sem mudar os pontos de chamada.

Importado pelo sandbox do workflow (`sessions.py`) com `imports_passed_through`: o fuso do aviso
é resolvido no import, fora do sandbox; nada aqui faz I/O em tempo de workflow."""

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutError, TimeoutType

from software_factory.notify.email import DEFAULT_ALERT_TIMEZONE
from software_factory.orchestration.cancellation import is_cancellation
from software_factory.orchestration.models import ProviderAvailability
from software_factory.orchestration.token_usage import provider_label
from software_factory.providers.base import (
    CREDIT_RETRY_INTERVAL,
    PROVIDER_USAGE_LIMIT,
    LimitReason,
    UsageLimitInfo,
    parse_usage_limit,
)

T = TypeVar("T")

SESSION_INTERRUPTED = "SessionInterrupted"
MAX_INTERRUPTIONS = 3
SESSION_HEARTBEAT_TIMEOUT = timedelta(minutes=2)

# Limite de uso: esperas seguidas na mesma sessão antes de perguntar no Linear em vez de esperar.
MAX_USAGE_LIMIT_WAITS = 3
USAGE_LIMIT_MARGIN = timedelta(minutes=2)
USAGE_LIMIT_MIN_WAIT = timedelta(minutes=15)
# `resets_at` além disso (formato mudou, milissegundos) é tratado como ausente.
USAGE_LIMIT_MAX_AHEAD = timedelta(days=8)


def _resume_timezone() -> tuple[tzinfo, str]:
    """`ALERT_TIMEZONE`, senão o default; sem dados de fuso na imagem, UTC (o worker sobe)."""
    for name in (os.environ.get("ALERT_TIMEZONE") or DEFAULT_ALERT_TIMEZONE, DEFAULT_ALERT_TIMEZONE):
        try:
            return ZoneInfo(name), name
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return UTC, "UTC"


# Fuso do horário de retomada no aviso, o mesmo do email de uso.
RESUME_TIMEZONE, RESUME_TIMEZONE_NAME = _resume_timezone()


def _no_wait(_: ActivityError | None, now: datetime) -> timedelta:
    return timedelta(0)


@dataclass(frozen=True)
class InterruptionPolicy:
    """Como reconhecer e tratar um motivo de interrupção.

    `label` é a causa em texto curto, para as mensagens. `wait(erro, agora)` é quanto esperar
    antes de repetir; `notice(erro, retomada, etapa, agora)`, se houver, vira um comentário no
    Linear (sem esperar resposta). Políticas com o mesmo `counter` somam interrupções seguidas;
    na `limit`-ésima, o workflow pergunta em vez de esperar."""

    name: str
    label: str
    detect: Callable[[ActivityError], bool]
    wait: Callable[[ActivityError, datetime], timedelta] = _no_wait
    notice: Callable[[ActivityError, datetime, str, datetime], str] | None = None
    counter: str = "worker"
    limit: int = MAX_INTERRUPTIONS
    # Limite de uso (PER-41): o workflow consulta `provider_availability` e decide entre failover,
    # espera até o reset (com teto) e espera indefinida (`usage_limit_step`).
    consults_providers: bool = False


def _is_heartbeat_timeout(error: ActivityError) -> bool:
    cause = error.cause
    return isinstance(cause, TimeoutError) and cause.type == TimeoutType.HEARTBEAT


def _is_session_interrupted(error: ActivityError) -> bool:
    cause = error.cause
    return isinstance(cause, ApplicationError) and cause.type == SESSION_INTERRUPTED


def _is_usage_limit(error: ActivityError) -> bool:
    cause = error.cause
    return isinstance(cause, ApplicationError) and cause.type == PROVIDER_USAGE_LIMIT


def _limit_details(error: ActivityError) -> UsageLimitInfo:
    """Os `details` do erro de limite, tolerante a `details` vazio ou malformado."""
    cause = error.cause
    if isinstance(cause, ApplicationError):
        return parse_usage_limit(cause)
    return UsageLimitInfo(None, LimitReason.UNKNOWN, None)


def _usable_reset(error: ActivityError, now: datetime) -> datetime | None:
    """O horário do reset, se informado e plausível (não além de `USAGE_LIMIT_MAX_AHEAD`)."""
    resets_at = _limit_details(error).resets_at
    if resets_at is None:
        return None
    try:
        reset = datetime.fromtimestamp(resets_at, tz=now.tzinfo)
    except (OverflowError, OSError, ValueError):
        return None
    return reset if reset <= now + USAGE_LIMIT_MAX_AHEAD else None


def usage_limit_wait(error: ActivityError, now: datetime) -> timedelta:
    """Até o reset mais a margem, nunca menos que `USAGE_LIMIT_MIN_WAIT`; sem reset utilizável,
    a espera mínima."""
    reset = _usable_reset(error, now)
    if reset is None:
        return USAGE_LIMIT_MIN_WAIT
    return max(reset + USAGE_LIMIT_MARGIN - now, USAGE_LIMIT_MIN_WAIT)


@dataclass(frozen=True)
class LimitStep:
    """O que fazer depois de um limite de uso: `failover_to` (repete já, sem contar) ou esperar
    `wait`. `capped` diz se a espera conta no teto `MAX_USAGE_LIMIT_WAITS`; `known_reset`, se a
    retomada é o reset informado (e não uma nova tentativa às cegas)."""

    wait: timedelta
    failover_to: str | None
    capped: bool
    known_reset: bool


def usage_limit_step(availability: ProviderAvailability, now: datetime) -> LimitStep:
    """Failover se há provedor elegível; senão espera o menor reset (com teto) ou, se algum
    bloqueado não informou reset, no máximo `CREDIT_RETRY_INTERVAL` (sem teto)."""
    if availability.provider is not None:
        return LimitStep(timedelta(0), availability.provider, False, False)
    reset_wait = None
    if availability.resets_at is not None:
        reset = datetime.fromtimestamp(availability.resets_at, tz=now.tzinfo)
        reset_wait = max(reset + USAGE_LIMIT_MARGIN - now, USAGE_LIMIT_MIN_WAIT)
    if availability.credit_retry or reset_wait is None:
        wait = CREDIT_RETRY_INTERVAL if reset_wait is None else min(reset_wait, CREDIT_RETRY_INTERVAL)
    else:
        wait = reset_wait
    return LimitStep(
        wait,
        None,
        capped=not availability.credit_retry,
        known_reset=reset_wait is not None and wait == reset_wait,
    )


def usage_limit_notice(
    error: ActivityError,
    resume_at: datetime,
    stage: str,
    now: datetime,
    *,
    known_reset: bool | None = None,
    blocked: tuple[str, ...] = (),
) -> str:
    """O aviso no Linear com o horário de retomada no fuso `RESUME_TIMEZONE`. `known_reset`:
    a retomada é o reset informado (None: deduz do erro). Com mais de um bloqueado, lista os
    provedores sem crédito."""
    info = _limit_details(error)
    provider = info.provider or "do provedor"
    local = resume_at.astimezone(RESUME_TIMEZONE)
    same_day = local.date() == now.astimezone(RESUME_TIMEZONE).date()
    hour = local.strftime("%H:%M" if same_day else "%d/%m %H:%M")
    zone = RESUME_TIMEZONE_NAME
    head = f"**software-factory: limite de uso atingido.** A sessão de {stage} parou"
    head += _REASON_TEXT[info.reason].format(provider=provider)
    error_reset = _usable_reset(error, now) is not None
    legacy = known_reset is None  # chamada sem a consulta de provedores
    if known_reset is None:
        known_reset = error_reset
    if not error_reset and info.reason != LimitReason.API_CREDIT:
        head += ", que não informou o horário do reset"
    if len(blocked) > 1:
        names = ", ".join(provider_label(p) for p in blocked)
        head += f". Nenhum provedor configurado tem crédito agora ({names})"
    if known_reset:
        return f"{head}. Retomo sozinho às {hour} ({zone}), depois do reset, sem contar tentativa."
    if not legacy:
        minutes = int(CREDIT_RETRY_INTERVAL.total_seconds() // 60)
        return f"{head}. Tento de novo às {hour} ({zone}) e a cada {minutes} min, sem contar tentativa."
    return f"{head}. Tento de novo às {hour} ({zone}), sem contar tentativa."


_REASON_TEXT = {
    LimitReason.FIVE_HOUR: " no limite da janela de 5 horas da conta {provider}",
    LimitReason.SEVEN_DAY: " no limite semanal da conta {provider}",
    LimitReason.API_CREDIT: " porque o crédito de API da conta {provider} acabou",
    LimitReason.UNKNOWN: " no limite de uso da conta {provider}",
}


WORKER_DOWN = InterruptionPolicy(
    "worker_down", "o worker caiu ou reiniciou", detect=_is_heartbeat_timeout
)
WORKER_SHUTDOWN = InterruptionPolicy(
    "worker_shutdown", "o worker foi desligado", detect=_is_session_interrupted
)

USAGE_LIMIT = InterruptionPolicy(
    "usage_limit",
    "a conta do provedor bateu o limite de uso",
    detect=_is_usage_limit,
    wait=usage_limit_wait,
    notice=usage_limit_notice,
    counter="usage_limit",
    limit=MAX_USAGE_LIMIT_WAITS + 1,
    consults_providers=True,
)

INTERRUPTION_POLICIES: tuple[InterruptionPolicy, ...] = (WORKER_DOWN, WORKER_SHUTDOWN, USAGE_LIMIT)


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
    maximum_attempts: int = 1,
) -> T:
    """`workflow.execute_activity` de uma sessão (sem retry por padrão; o limite de uso é
    `non_retryable`); interrupção vira `SessionInterruption`, qualquer outra falha re-levanta o
    `ActivityError`."""
    try:
        return await workflow.execute_activity(
            activity,
            arg,
            result_type=result_type,
            start_to_close_timeout=start_to_close_timeout,
            heartbeat_timeout=heartbeat_timeout or SESSION_HEARTBEAT_TIMEOUT,
            retry_policy=RetryPolicy(maximum_attempts=maximum_attempts),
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
