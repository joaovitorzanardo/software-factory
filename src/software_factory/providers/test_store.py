"""Último resultado do teste de conexão de cada provedor no SQLite (mesmo arquivo do `TokenStore`).

As chamadas são síncronas: em código async, use `asyncio.to_thread`.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_tests(
    provider TEXT PRIMARY KEY, tested_at TEXT NOT NULL, ok INTEGER NOT NULL,
    auth_error INTEGER NOT NULL, message TEXT, account TEXT, plan TEXT,
    fingerprint TEXT NOT NULL);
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


class ProviderTestStore:
    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)

    def record(self, test: ConnectionTest) -> None:
        """Grava o resultado; o último gravado vence."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO provider_tests(provider, tested_at, ok, auth_error, message, account,"
                " plan, fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(provider) DO UPDATE SET tested_at = excluded.tested_at,"
                " ok = excluded.ok, auth_error = excluded.auth_error, message = excluded.message,"
                " account = excluded.account, plan = excluded.plan,"
                " fingerprint = excluded.fingerprint",
                (
                    test.provider,
                    test.tested_at.astimezone(UTC).isoformat(),
                    int(test.ok),
                    int(test.auth_error),
                    test.message,
                    test.account,
                    test.plan,
                    test.fingerprint,
                ),
            )

    def last(self, provider: str) -> ConnectionTest | None:
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT tested_at, ok, auth_error, message, account, plan, fingerprint"
                " FROM provider_tests WHERE provider = ?",
                (provider,),
            ).fetchone()
        if row is None:
            return None
        tested_at, ok, auth_error, message, account, plan, fingerprint = row
        return ConnectionTest(
            provider,
            datetime.fromisoformat(tested_at),
            bool(ok),
            bool(auth_error),
            message,
            account,
            plan,
            fingerprint,
        )
