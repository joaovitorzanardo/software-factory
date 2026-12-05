"""Leituras só leitura de projetos para a API da UI (PER-29, parte 2).

Complementa `ui.reads` sem mudá-lo: mesmas regras (`conn` pode ser `None`; tabela ou coluna
ausente = sem dados).
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.reads import columns, parse_iso, tables

_PROJECT_COLUMNS = (
    "project_id", "name", "prefix", "description", "url", "repo", "default_branch",
    "test_command", "trigger_labels",
)  # fmt: skip


@dataclass(frozen=True)
class ProjectRow:
    project_id: str
    name: str
    prefix: str | None = None
    description: str | None = None
    url: str | None = None
    repo: str | None = None
    default_branch: str | None = None
    test_command: str | None = None
    trigger_labels: tuple[str, ...] = ()


def _labels(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    try:
        decoded = json.loads(value)
    except ValueError:
        return ()
    if not isinstance(decoded, list):
        return ()
    return tuple(str(label) for label in decoded)


def load_projects(conn: sqlite3.Connection | None) -> dict[str, ProjectRow]:
    """Projetos por `project_id`; `trigger_labels` decodificado (JSON inválido → `()`)."""
    if "projects" not in tables(conn):
        return {}
    present = columns(conn, "projects")
    fields = [c if c in present else f"NULL AS {c}" for c in _PROJECT_COLUMNS]
    result: dict[str, ProjectRow] = {}
    for row in conn.execute(f"SELECT {', '.join(fields)} FROM projects"):
        data = {key: row[key] for key in row.keys()}
        data["trigger_labels"] = _labels(data["trigger_labels"])
        result[data["project_id"]] = ProjectRow(**data)
    return result


@dataclass(frozen=True)
class SessionCost:
    issue_id: str
    stage: str
    recorded_at: datetime
    tokens: TokenCounts
    cost_usd: float | None


def session_costs(conn: sqlite3.Connection | None, since: datetime) -> list[SessionCost]:
    """Sessões com `recorded_at >= since`; data nula ou inválida fica fora."""
    if "sessions" not in tables(conn):
        return []
    result: list[SessionCost] = []
    for issue_id, stage, recorded, inp, out, creation, read, cost in conn.execute(
        "SELECT issue_id, stage, recorded_at, input_tokens, output_tokens,"
        " cache_creation_tokens, cache_read_tokens, cost_usd FROM sessions"
    ):
        when = parse_iso(recorded)
        if when is None or when < since:
            continue
        tokens = TokenCounts(inp or 0, out or 0, creation or 0, read or 0)
        result.append(SessionCost(issue_id, stage, when, tokens, cost))
    return result


def merge_times(conn: sqlite3.Connection | None) -> dict[str, datetime]:
    """Data do merge por issue: `issue_merges.recorded_at`; sem linha lá, `issues.finished_at` da
    issue com `pr_state = 'merged'` (a regra de `reads.merges_between`)."""
    present = tables(conn)
    raw: dict[str, str | None] = {}
    if "issues" in present and {"finished_at", "pr_state"} <= columns(conn, "issues"):
        for issue_id, finished in conn.execute(
            "SELECT issue_id, finished_at FROM issues WHERE pr_state = 'merged'"
        ):
            raw[issue_id] = finished
    if "issue_merges" in present:
        for issue_id, recorded in conn.execute("SELECT issue_id, recorded_at FROM issue_merges"):
            if parse_iso(recorded) is not None or issue_id not in raw:
                raw[issue_id] = recorded
    result = {issue_id: parse_iso(value) for issue_id, value in raw.items()}
    return {issue_id: value for issue_id, value in result.items() if value is not None}


def first_test_status(conn: sqlite3.Connection | None) -> dict[str, str]:
    """O `status` da execução de testes de menor `started_at`, por issue."""
    if "test_runs" not in tables(conn):
        return {}
    first: dict[str, tuple[datetime, str]] = {}
    for issue_id, started, status in conn.execute(
        "SELECT issue_id, started_at, status FROM test_runs WHERE issue_id IS NOT NULL"
        " ORDER BY rowid"
    ):
        when = parse_iso(started)
        if when is None:
            continue
        if issue_id not in first or when < first[issue_id][0]:
            first[issue_id] = (when, status)
    return {issue_id: status for issue_id, (_, status) in first.items()}


def answer_times(conn: sqlite3.Connection | None) -> dict[str, list[datetime]]:
    """`created_at` dos eventos `answer` (perguntas respondidas), por issue."""
    if "events" not in tables(conn):
        return {}
    result: dict[str, list[datetime]] = {}
    for issue_id, created in conn.execute(
        "SELECT issue_id, created_at FROM events WHERE kind = 'answer' ORDER BY created_at, rowid"
    ):
        when = parse_iso(created)
        if when is not None:
            result.setdefault(issue_id, []).append(when)
    return result
