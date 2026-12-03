"""Estado global do limite de cada provedor no SQLite (mesmo arquivo do `TokenStore`).

Guarda o último limite detectado de cada provedor. É gravado e limpo só pela activity de sessão
(`SandboxActivities._run_session`). As chamadas são síncronas: em código async, use
`asyncio.to_thread`.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from software_factory.providers.base import LimitReason
from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_limits(
    provider TEXT PRIMARY KEY, reason TEXT NOT NULL, resets_at INTEGER,
    detected_at TEXT NOT NULL);
"""


@dataclass(frozen=True)
class ProviderLimit:
    provider: str
    reason: LimitReason
    resets_at: int | None  # epoch s; None = ativo até uma sessão terminar sem limite
    detected_at: datetime  # com fuso


def _stamp(moment: datetime) -> str:
    """Texto ordenável: sempre UTC e com microssegundos, para comparar como string no SQLite."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


class ProviderLimitStore:
    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)

    def record(self, limit: ProviderLimit) -> None:
        """Grava o limite do provedor; o último gravado vence."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO provider_limits(provider, reason, resets_at, detected_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(provider) DO UPDATE SET reason = excluded.reason,"
                " resets_at = excluded.resets_at, detected_at = excluded.detected_at",
                (limit.provider, str(limit.reason), limit.resets_at, _stamp(limit.detected_at)),
            )

    def clear(self, provider: str, started_before: datetime) -> bool:
        """Apaga o limite do provedor se ele foi detectado até `started_before` (o início da sessão
        que terminou sem limite); um limite detectado depois, por outra sessão, fica. Devolve se
        apagou."""
        with closing(connect(self._path)) as conn, conn:
            cursor = conn.execute(
                "DELETE FROM provider_limits WHERE provider = ? AND detected_at <= ?",
                (provider, _stamp(started_before)),
            )
            return cursor.rowcount > 0

    def active(self, provider: str, now: datetime) -> ProviderLimit | None:
        """O limite gravado do provedor, se ainda vale: sem `resets_at` ou antes dele."""
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT reason, resets_at, detected_at FROM provider_limits WHERE provider = ?",
                (provider,),
            ).fetchone()
        if row is None:
            return None
        reason, resets_at, detected_at = row
        if resets_at is not None and now.timestamp() >= resets_at:
            return None
        try:
            parsed = LimitReason(reason)
        except ValueError:
            parsed = LimitReason.UNKNOWN
        return ProviderLimit(provider, parsed, resets_at, datetime.fromisoformat(detected_at))
