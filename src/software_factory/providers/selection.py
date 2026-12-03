"""Escolha pura do provedor da sessão: config (PER-40) + limites ativos (PER-44) (PER-41)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from software_factory.providers.base import CREDIT_RETRY_INTERVAL
from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.limit_store import ProviderLimit


@dataclass(frozen=True)
class ProviderChoice:
    provider: str | None  # o elegível, ou None
    failover_from: str | None  # primário pulado por limite (só quando `provider` é o fallback)
    resets_at: int | None  # menor `resets_at` entre os bloqueados, só quando `provider` é None
    credit_retry: bool  # algum bloqueado não tem `resets_at`
    blocked: tuple[str, ...]  # elegíveis bloqueados, na ordem da config


def blocks(limit: ProviderLimit | None, now: datetime) -> bool:
    """O limite vale: antes do `resets_at` ou, sem ele, por `CREDIT_RETRY_INTERVAL` desde a
    detecção (depois disso o provedor é testado de novo)."""
    if limit is None:
        return False
    if limit.resets_at is not None:
        return now.timestamp() < limit.resets_at
    return now - limit.detected_at < CREDIT_RETRY_INTERVAL


def choose_provider(
    config: ProviderConfig,
    limits: Mapping[str, ProviderLimit | None],
    now: datetime,
    *,
    usable: Callable[[str], bool],
) -> ProviderChoice:
    """O primeiro elegível sem limite: o primário e, com failover, o fallback utilizável.

    `usable` só é consultado para o fallback; o primário sem credencial falha no `build`."""
    eligible = [config.primary]
    if config.failover and config.fallback is not None and usable(config.fallback):
        eligible.append(config.fallback)
    blocked: list[str] = []
    for provider in eligible:
        if not blocks(limits.get(provider), now):
            failover_from = config.primary if provider != config.primary else None
            return ProviderChoice(provider, failover_from, None, False, tuple(blocked))
        blocked.append(provider)
    resets = [
        limit.resets_at
        for p in blocked
        if (limit := limits.get(p)) is not None and limit.resets_at is not None
    ]
    credit_retry = any((limit := limits.get(p)) is not None and limit.resets_at is None for p in blocked)
    return ProviderChoice(None, None, min(resets) if resets else None, credit_retry, tuple(blocked))
