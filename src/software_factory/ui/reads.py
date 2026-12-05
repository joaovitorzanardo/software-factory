"""Consultas só leitura ao `TOKEN_USAGE_DB` para a UI (PER-29).

Tudo passa por `storage.connect_readonly`: nenhum `GET` cria arquivo, tabela ou coluna. Banco
ausente, tabela ausente ou coluna ausente (banco antigo) viram "sem dados", nunca exceção.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime

from software_factory.orchestration.token_usage import TokenCounts, WindowSample
from software_factory.storage import DatabaseMissing, connect_readonly


@contextmanager
def readonly(path: str) -> Iterator[sqlite3.Connection | None]:
    """Conexão só leitura com `sqlite3.Row`; `None` quando o banco não existe."""
    try:
        conn = connect_readonly(path)
    except DatabaseMissing:
        yield None
        return
    with closing(conn):
        conn.row_factory = sqlite3.Row
        yield conn


def tables(conn: sqlite3.Connection | None) -> set[str]:
    if conn is None:
        return set()
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def columns(conn: sqlite3.Connection | None, table: str) -> set[str]:
    if conn is None:
        return set()
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def tokens_json(tokens: TokenCounts, cost_usd: float | None) -> dict:
    """Tokens nas quatro partes, com o total e o custo (`None` quando nenhuma sessão tem custo)."""
    return {
        "input": tokens.input_tokens,
        "output": tokens.output_tokens,
        "cache_write": tokens.cache_creation_tokens,
        "cache_read": tokens.cache_read_tokens,
        "total": tokens.total,
        "cost_usd": cost_usd,
    }


def latest_window(
    conn: sqlite3.Connection | None, provider: str, now: datetime
) -> WindowSample | None:
    """Mesma regra do `TokenStore.latest_window`: maior `resets_at`, depois maior utilização; `None`
    sem amostra ou com a janela já virada."""
    if "session_windows" not in tables(conn):
        return None
    has_provider = "provider" in columns(conn, "session_windows")
    where = "WHERE provider = ?" if has_provider else ""
    params = (provider,) if has_provider else ()
    if not has_provider and provider != "claude":
        return None
    row = conn.execute(
        f"SELECT resets_at, util_first, util_last FROM session_windows {where}"
        " ORDER BY resets_at DESC, util_last DESC LIMIT 1",
        params,
    ).fetchone()
    if row is None or now.timestamp() >= row[0]:
        return None
    return WindowSample(row[0], row[1], row[2])


def workspace_counts(conn: sqlite3.Connection | None) -> tuple[int, int]:
    """`(projetos, sessões)`; tabela ausente conta 0."""
    present = tables(conn)
    projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] if "projects" in present else 0
    sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] if "sessions" in present else 0
    return projects, sessions
