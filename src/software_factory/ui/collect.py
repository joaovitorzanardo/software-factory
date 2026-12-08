"""Junta o SQLite e o visibility do Temporal para as rotas da UI (PER-29)."""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from software_factory.ui import reads
from software_factory.ui.assemble import IssueItem, build_items
from software_factory.ui.temporal_reads import TemporalUnavailable, list_issue_runs


@dataclass(frozen=True)
class Collected:
    items: list[IssueItem]
    temporal_available: bool
    truncated: bool


@dataclass(frozen=True)
class _Sources:
    issues: dict
    usage: dict
    activity: dict
    questions: list
    failures: dict
    tests: dict
    running: dict


def _load(db_path: str) -> _Sources:
    with reads.readonly(db_path) as conn:
        return _Sources(
            issues=reads.load_issues(conn),
            usage=reads.load_usage(conn),
            activity=reads.activity_times(conn),
            questions=reads.open_questions(conn),
            failures=reads.last_event(conn, "failure"),
            tests=reads.last_tests(conn),
            running=reads.running_providers(conn),
        )


def _build(sources: _Sources, runs: dict, now: datetime) -> list[IssueItem]:
    return build_items(
        sources.issues, sources.usage, runs, sources.activity, sources.questions,
        sources.failures, sources.tests, now, running=sources.running,
    )  # fmt: skip


async def collect(db_path: str, temporal: Any, since: datetime, now: datetime) -> Collected:
    """Todas as issues com o estado do visibility. As issues que o SQLite põe no período também
    entram na consulta de histórico, para não ficarem sem estado quando o run é antigo."""
    sources = await asyncio.to_thread(_load, db_path)
    recent = [
        item.issue_id
        for item in _build(sources, {}, now)
        if item.updated_at is not None and item.updated_at >= since
    ]
    try:
        listing = await list_issue_runs(temporal, since, extra_ids=recent)
    except TemporalUnavailable:
        return Collected(_build(sources, {}, now), temporal_available=False, truncated=False)
    return Collected(_build(sources, listing.runs, now), True, listing.truncated)
