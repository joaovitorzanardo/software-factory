"""Textos prontos da tela de provedores (funções puras): onde as tarefas rodam agora ("Task
providers"), o conector entre primário e fallback e o impacto de desconectar um provedor.

Textos em inglês, como os da UI. Horários não entram nos textos: a hora vai em `resumes_at`.
Desconectar o primário não muda `choose_provider`: o failover só cobre limite de uso, e sem
credencial a sessão falha no `build`. Por isso o primário sem credencial dá `stopped`, mesmo com
failover ligado.
"""

from collections.abc import Callable
from dataclasses import dataclass

from software_factory.orchestration.token_usage import provider_label
from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.selection import ProviderChoice

_NO_FAILOVER_DETAIL = "Tasks stay on the primary provider when it reaches its usage limit."


@dataclass(frozen=True)
class TaskSummary:
    state: str  # "primary", "failover", "paused" ou "stopped"
    active_provider: str | None
    failover_from: str | None
    text: str
    resumes_at: int | None  # epoch; só em "paused", quando há `resets_at`


@dataclass(frozen=True)
class Impact:
    code: str  # "stops_tasks", "loses_failover" ou "none"
    text: str


def task_summary(
    config: ProviderConfig, choice: ProviderChoice, usable: Callable[[str], bool]
) -> TaskSummary:
    """Resumo de onde as tarefas rodam, a partir da escolha de `choose_provider`."""
    primary = provider_label(config.primary)
    if choice.provider is None:
        return TaskSummary(
            "paused",
            None,
            None,
            "Tasks are paused: every provider in use hit its usage limit.",
            choice.resets_at,
        )
    if choice.provider == config.primary and not usable(config.primary):
        return TaskSummary(
            "stopped", None, None, f"Tasks are stopped: connect {primary} to run them.", None
        )
    if choice.failover_from is not None:
        active = provider_label(choice.provider)
        return TaskSummary(
            "failover",
            choice.provider,
            choice.failover_from,
            f"{primary} hit its usage limit, so tasks run on {active}.",
            None,
        )
    return TaskSummary("primary", config.primary, None, f"All tasks run on {primary}.", None)


def disconnect_impact(provider: str, config: ProviderConfig) -> Impact:
    """O que acontece com as tarefas se a credencial de `provider` for removida."""
    primary = provider_label(config.primary)
    if provider == config.primary:
        if config.failover and config.fallback is not None:
            fallback = provider_label(config.fallback)
            return Impact(
                "stops_tasks",
                f"Tasks that use {primary} will stop until you connect it again. "
                f"Failover only switches to {fallback} on usage limits.",
            )
        return Impact(
            "stops_tasks",
            f"Failover is off. Tasks that use {primary} will stop until you connect a provider again.",
        )
    if provider == config.fallback and config.failover:
        name = provider_label(provider)
        return Impact(
            "loses_failover",
            f"Tasks keep running on {primary}, but won't switch to {name} "
            f"when {primary} hits its usage limit.",
        )
    return Impact("none", "Tasks are not affected.")


def connector(config: ProviderConfig) -> tuple[str, str]:
    """Título e detalhe do conector entre o primário e o fallback."""
    if config.fallback is None:
        return "No fallback provider", _NO_FAILOVER_DETAIL
    if not config.failover:
        return "Automatic failover is off", _NO_FAILOVER_DETAIL
    return (
        f"If {provider_label(config.primary)} hits its usage limit → "
        f"switch to {provider_label(config.fallback)}",
        "Switches to the fallback provider at the next session. Work done so far is kept.",
    )
