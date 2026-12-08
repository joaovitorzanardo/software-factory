"""Último resultado do teste de conexão de cada provedor no SQLite (mesmo arquivo do `TokenStore`).

As chamadas são síncronas: em código async, use `asyncio.to_thread`.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_tests(
    provider TEXT PRIMARY KEY, tested_at TEXT NOT NULL, ok INTEGER NOT NULL,
    auth_error INTEGER NOT NULL, message TEXT, account TEXT, plan TEXT,
    fingerprint TEXT NOT NULL, error_code TEXT, http_status INTEGER);
"""


@dataclass(frozen=True)
class ConnectionTest:
    provider: str
    tested_at: datetime  # com fuso
    ok: bool
    auth_error: bool  # o provedor recusou a credencial (401/403)
    message: str | None
    account: str | None
    plan: str | None
    # Impressão digital da credencial testada: um teste de outra credencial não vale para a atual.
    fingerprint: str
    # Código estável do erro: `rejected`, `network`, `blocked` ou `provider_error`; None quando ok.
    error_code: str | None = None
    http_status: int | None = None  # status HTTP da resposta que decidiu o resultado, se houve


_MIGRATED_COLUMNS = (("error_code", "TEXT"), ("http_status", "INTEGER"))


class ProviderTestStore:
    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(provider_tests)")}
            for name, kind in _MIGRATED_COLUMNS:
                if name in columns:
                    continue
                try:
                    conn.execute(f"ALTER TABLE provider_tests ADD COLUMN {name} {kind}")
                except sqlite3.OperationalError as error:
                    # Outro processo migrou entre o PRAGMA e o ALTER.
                    if "duplicate column" not in str(error):
                        raise

    def record(self, test: ConnectionTest) -> None:
        """Grava o resultado; o último gravado vence."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO provider_tests(provider, tested_at, ok, auth_error, message, account,"
                " plan, fingerprint, error_code, http_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(provider) DO UPDATE SET tested_at = excluded.tested_at,"
                " ok = excluded.ok, auth_error = excluded.auth_error, message = excluded.message,"
                " account = excluded.account, plan = excluded.plan,"
                " fingerprint = excluded.fingerprint, error_code = excluded.error_code,"
                " http_status = excluded.http_status",
                (
                    test.provider,
                    test.tested_at.astimezone(UTC).isoformat(),
                    int(test.ok),
                    int(test.auth_error),
                    test.message,
                    test.account,
                    test.plan,
                    test.fingerprint,
                    test.error_code,
                    test.http_status,
                ),
            )

    def last(self, provider: str) -> ConnectionTest | None:
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT tested_at, ok, auth_error, message, account, plan, fingerprint,"
                " error_code, http_status FROM provider_tests WHERE provider = ?",
                (provider,),
            ).fetchone()
        if row is None:
            return None
        tested_at, ok, auth_error, message, account, plan, fingerprint, error_code, http_status = row
        return ConnectionTest(
            provider,
            datetime.fromisoformat(tested_at),
            bool(ok),
            bool(auth_error),
            message,
            account,
            plan,
            fingerprint,
            error_code,
            http_status,
        )
