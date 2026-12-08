"""Tipos e registro em memória dos fluxos de sign-in pendentes (PER-43).

Os fluxos de cada provedor (`signin_claude`, `signin_codex`) satisfazem `SignInFlow` e devolvem
`SignInResult`. Este módulo não conhece httpx nem detalhes de provedor. Os fluxos pendentes vivem só
na memória do processo: depois de um restart o id deixa de existir (404).
"""

import asyncio
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

# Quanto tempo um fluxo terminado ou expirado continua consultável.
RETENTION = timedelta(minutes=10)


class SignInState(StrEnum):
    PENDING = "pending"
    CONNECTED = "connected"
    EXPIRED = "expired"
    DENIED = "denied"
    FAILED = "failed"


@dataclass(frozen=True)
class SignInResult:
    state: SignInState
    message: str | None = None
    # Só com CONNECTED; fora do repr para não vazar em log.
    credential: str | None = field(default=None, repr=False)
    expires_at: datetime | None = None
    # Código estável do motivo (`expired`, `denied`, `provider_error`, ...); None em pending normal
    # e connected. Constante, nunca leva segredo.
    error: str | None = None


class InvalidCode(Exception):
    """Código colado recusado (Claude). Mensagem fixa, nunca com o código."""


class SignInUnavailable(Exception):
    """Rede, 5xx ou 429 do provedor. Mensagem só com o tipo do erro ou o status."""


class SignInFlow(Protocol):
    provider: str
    expires_at: datetime

    def describe(self) -> dict[str, Any]:
        """Campos públicos da resposta do `POST /signin` (sem `signin_id`)."""
        ...


@dataclass
class PendingSignIn:
    id: str
    flow: SignInFlow
    lock: asyncio.Lock
    # Estado terminal já tratado (sem `credential`).
    outcome: SignInResult | None = None


class PendingSignIns:
    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._clock = clock
        self._entries: dict[str, PendingSignIn] = {}
        self._lock = asyncio.Lock()

    def _sweep(self) -> None:
        now = self._clock()
        for key in [k for k, e in self._entries.items() if e.flow.expires_at + RETENTION <= now]:
            del self._entries[key]

    async def open(self, flow: SignInFlow) -> PendingSignIn:
        """Registra o fluxo e descarta o pendente do mesmo provedor."""
        async with self._lock:
            self._sweep()
            for key in [k for k, e in self._entries.items() if e.flow.provider == flow.provider]:
                del self._entries[key]
            entry = PendingSignIn(secrets.token_urlsafe(16), flow, asyncio.Lock())
            self._entries[entry.id] = entry
            return entry

    async def find(self, provider: str, signin_id: str) -> PendingSignIn | None:
        async with self._lock:
            self._sweep()
            entry = self._entries.get(signin_id)
            return entry if entry and entry.flow.provider == provider else None

    async def cancel(self, provider: str, signin_id: str) -> bool:
        async with self._lock:
            self._sweep()
            entry = self._entries.get(signin_id)
            if entry is None or entry.flow.provider != provider:
                return False
            del self._entries[signin_id]
            return True
