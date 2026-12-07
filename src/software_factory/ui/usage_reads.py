"""Leituras só leitura da tela Usage (PER-29, parte 3).

Os períodos são `[start, end)` comparados como data (via `reads.parse_iso`), em Python, como o
`reads.cost_between`: data vazia ou inválida fica de fora sem erro. Banco, tabela ou coluna
ausente = sem dados.
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.reads import columns, parse_iso, tables


@dataclass(frozen=True)
class UsageSession:
    key: str
    issue_id: str
    stage: str
    activity: str | None
    kind: str | None  # `session_kind` (PER-45); `None` antes dela
    round: int | None
    provider: str
    recorded_at: datetime
    tokens: TokenCounts
    cost_usd: float | None


def _inside(value: str | None, start: datetime, end: datetime) -> datetime | None:
    parsed = parse_iso(value)
    return parsed if parsed is not None and start <= parsed < end else None


def _column(present: set[str], name: str, default: str = "NULL") -> str:
    return name if name in present else f"{default} AS {name}"


def load_sessions(
    conn: sqlite3.Connection | None, start: datetime, end: datetime
) -> list[UsageSession]:
    """Sessões com `recorded_at` em `[start, end)`."""
    if "sessions" not in tables(conn):
        return []
    present = columns(conn, "sessions")
    rows = conn.execute(
        "SELECT key, issue_id, stage, activity, recorded_at, input_tokens, output_tokens,"
        " cache_creation_tokens, cache_read_tokens, cost_usd,"
        f" {_column(present, 'session_kind')}, {_column(present, 'round')},"
        f" {_column(present, 'provider', repr('claude'))} FROM sessions"
    ).fetchall()
    result = []
    for row in rows:
        when = _inside(row["recorded_at"], start, end)
        if when is None:
            continue
        result.append(
            UsageSession(
                key=row["key"],
                issue_id=row["issue_id"],
                stage=row["stage"],
                activity=row["activity"],
                kind=row["session_kind"],
                round=row["round"],
                provider=row["provider"] or "claude",
                recorded_at=when,
                tokens=TokenCounts(
                    row["input_tokens"] or 0,
                    row["output_tokens"] or 0,
                    row["cache_creation_tokens"] or 0,
                    row["cache_read_tokens"] or 0,
                ),
                cost_usd=row["cost_usd"],
            )
        )
    return result


def total_costs(
    conn: sqlite3.Connection | None, issue_ids: Iterable[str]
) -> dict[str, float | None]:
    """Custo de todas as sessões de cada issue pedida, em qualquer data; `None` sem custo
    conhecido."""
    ids = tuple(dict.fromkeys(issue_ids))
    if not ids or "sessions" not in tables(conn):
        return {}
    costs: dict[str, list[float]] = {}
    marks = ", ".join("?" * len(ids))
    for issue_id, cost in conn.execute(
        f"SELECT issue_id, cost_usd FROM sessions WHERE issue_id IN ({marks})", ids
    ):
        found = costs.setdefault(issue_id, [])
        if cost is not None:
            found.append(cost)
    return {issue_id: (sum(values) if values else None) for issue_id, values in costs.items()}


def merged_between(conn: sqlite3.Connection | None, start: datetime, end: datetime) -> set[str]:
    """Issues mergeadas em `[start, end)`: `issue_merges.recorded_at`; sem linha lá,
    `issues.finished_at` com `pr_state = 'merged'` (regra do `reads.merges_between`)."""
    present = tables(conn)
    when: dict[str, str | None] = {}
    if "issues" in present and {"finished_at", "pr_state"} <= columns(conn, "issues"):
        for issue_id, finished in conn.execute(
            "SELECT issue_id, finished_at FROM issues WHERE pr_state = 'merged'"
        ):
            when[issue_id] = finished
    if "issue_merges" in present:
        for issue_id, recorded in conn.execute("SELECT issue_id, recorded_at FROM issue_merges"):
            when[issue_id] = recorded
    return {issue_id for issue_id, value in when.items() if _inside(value, start, end)}


def _count_by_issue(rows: Iterable[tuple[str, str | None]], start: datetime, end: datetime):
    counts: dict[str, int] = {}
    for issue_id, value in rows:
        if _inside(value, start, end):
            counts[issue_id] = counts.get(issue_id, 0) + 1
    return counts


def review_rounds_between(
    conn: sqlite3.Connection | None, start: datetime, end: datetime
) -> dict[str, int] | None:
    """Rodadas de review por issue em `[start, end)`; `None` sem a tabela (banco antigo)."""
    if "review_rounds" not in tables(conn):
        return None
    rows = conn.execute("SELECT issue_id, recorded_at FROM review_rounds")
    return _count_by_issue(rows, start, end)


def questions_between(
    conn: sqlite3.Connection | None, start: datetime, end: datetime
) -> dict[str, int]:
    """Perguntas (abertas ou fechadas) criadas em `[start, end)`, por issue."""
    if "events" not in tables(conn):
        return {}
    rows = conn.execute("SELECT issue_id, created_at FROM events WHERE kind = 'question'")
    return _count_by_issue(rows, start, end)


def question_reasons_between(
    conn: sqlite3.Connection | None, start: datetime, end: datetime
) -> dict[str, list[str | None]]:
    """`reason` de cada pergunta (aberta ou fechada) criada em `[start, end)`, por issue, em ordem
    de `created_at` (PER-70). Sem a coluna `reason` (banco antigo), `None` em cada pergunta."""
    if "events" not in tables(conn):
        return {}
    reason = _column(columns(conn, "events"), "reason")
    rows = conn.execute(
        f"SELECT issue_id, created_at, {reason} FROM events WHERE kind = 'question'"
    ).fetchall()
    found = []
    for issue_id, created_at, value in rows:
        when = _inside(created_at, start, end)
        if when is not None:
            found.append((when, issue_id, value))
    result: dict[str, list[str | None]] = {}
    for _, issue_id, value in sorted(found, key=lambda item: item[0]):
        result.setdefault(issue_id, []).append(value)
    return result
