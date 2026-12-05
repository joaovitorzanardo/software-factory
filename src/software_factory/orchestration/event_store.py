"""Persistência em SQLite dos eventos da execução de cada issue (PER-18).

Mora no mesmo banco do `TokenStore` (`TOKEN_USAGE_DB`) e não mexe no `PRAGMA user_version` dele.
Uma pergunta nasce aberta (`closed_at` nulo) e fecha com a resposta, a falha, a parada ou o merge."""

import json
import sqlite3
from contextlib import closing

from software_factory.orchestration.models import EventKind, ExecutionEvent
from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, workflow_id TEXT NOT NULL, run_id TEXT,
    activity TEXT, level TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, detail TEXT,
    reason TEXT, comment_id TEXT, files TEXT, sha TEXT, question_key TEXT,
    created_at TEXT NOT NULL, expires_at TEXT, closed_at TEXT);
CREATE INDEX IF NOT EXISTS events_issue ON events(issue_id);
CREATE INDEX IF NOT EXISTS events_open ON events(kind, closed_at);
"""

# Eventos que encerram toda pergunta aberta do mesmo workflow.
_CLOSING_KINDS = (EventKind.FAILURE.value, EventKind.STOPPED.value, EventKind.MERGED.value)


def _row(row) -> dict:
    data = dict(row)
    data["files"] = json.loads(data["files"]) if data["files"] else []
    return data


class EventStore:
    """Chamadas síncronas (use `asyncio.to_thread` nas activities)."""

    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)

    def record(self, event: ExecutionEvent) -> None:
        """Grava o evento (a mesma key de novo é ignorada) e aplica o fechamento, idempotente."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT OR IGNORE INTO events(key, issue_id, workflow_id, run_id, activity,"
                " level, kind, text, detail, reason, comment_id, files, sha, question_key,"
                " created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event.key, event.issue_id, event.workflow_id, event.run_id, event.activity,
                    str(event.level), str(event.kind), event.text, event.detail, event.reason,
                    event.comment_id, json.dumps(list(event.files)) if event.files else None,
                    event.sha, event.question_key, event.created_at, event.expires_at,
                ),
            )
            if event.kind == EventKind.ANSWER and event.question_key:
                conn.execute(
                    "UPDATE events SET closed_at = ? WHERE key = ? AND closed_at IS NULL",
                    (event.created_at, event.question_key),
                )
            elif event.kind in _CLOSING_KINDS:
                conn.execute(
                    "UPDATE events SET closed_at = ? WHERE workflow_id = ? AND kind = ?"
                    " AND closed_at IS NULL",
                    (event.created_at, event.workflow_id, EventKind.QUESTION.value),
                )

    def open_questions(self) -> list[dict]:
        """Perguntas sem fechamento, as mais antigas primeiro."""
        with closing(connect(self._path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM events WHERE kind = ? AND closed_at IS NULL ORDER BY created_at, rowid",
                (EventKind.QUESTION.value,),
            ).fetchall()
        return [_row(r) for r in rows]

    def issue_events(self, issue_id: str) -> list[dict]:
        with closing(connect(self._path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM events WHERE issue_id = ? ORDER BY created_at, rowid", (issue_id,)
            ).fetchall()
        return [_row(r) for r in rows]
