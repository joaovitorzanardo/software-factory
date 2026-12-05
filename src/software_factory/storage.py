"""Conexão SQLite compartilhada (tokens e provedores): WAL e busy timeout."""

import sqlite3
from pathlib import Path
from urllib.parse import quote

BUSY_TIMEOUT_S = 30


class DatabaseMissing(Exception):
    """O banco ainda não existe (a UI trata como "sem dados")."""


def connect(path: str) -> sqlite3.Connection:
    """Abre o banco com busy timeout e journal WAL (o chamador fecha com `closing`)."""
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_S)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def connect_readonly(path: str) -> sqlite3.Connection:
    """Abre o banco só para leitura (`mode=ro`), para as leituras da UI; o chamador fecha com `closing`.

    Não cria o arquivo: banco ausente levanta `DatabaseMissing`. Não mexe no `journal_mode`.
    """
    resolved = Path(path).resolve()
    if not resolved.exists():
        raise DatabaseMissing(path)
    return sqlite3.connect(f"file:{quote(str(resolved))}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_S)
