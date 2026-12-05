"""Hora do último webhook do Linear (`factory_state`), para o aviso "No events from Linear" da UI.

Mora no `TOKEN_USAGE_DB` e é uma das poucas escritas da `api` (a outra é a config/credenciais de
provedores). A tabela é criada com `IF NOT EXISTS`, fora do `PRAGMA user_version` do `TokenStore`.
As chamadas são síncronas: o handler do webhook usa `asyncio.to_thread`.
"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from software_factory.storage import DatabaseMissing, connect, connect_readonly

_KEY = "last_webhook_at"


class WebhookStore:
    def __init__(self, path: str) -> None:
        # Não toca no disco: montar o app (nos testes, inclusive) não cria o banco.
        self.path = path

    def touch(self, now: datetime) -> None:
        value = now.astimezone(UTC).isoformat()
        with closing(connect(self.path)) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS factory_state("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT INTO factory_state(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (_KEY, value, value),
            )

    def last_received(self) -> datetime | None:
        """Hora do último webhook válido; `None` sem banco, sem tabela ou sem linha."""
        try:
            with closing(connect_readonly(self.path)) as conn:
                row = conn.execute("SELECT value FROM factory_state WHERE key = ?", (_KEY,)).fetchone()
        except DatabaseMissing:
            return None
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return None
            raise
        return datetime.fromisoformat(row[0]) if row else None
