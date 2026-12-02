"""Conexão SQLite compartilhada (tokens e provedores): WAL e busy timeout."""

import sqlite3

BUSY_TIMEOUT_S = 30


def connect(path: str) -> sqlite3.Connection:
    """Abre o banco com busy timeout e journal WAL (o chamador fecha com `closing`)."""
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_S)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn
