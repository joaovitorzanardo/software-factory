"""Rotas `GET /api/usage` e `GET /api/usage/issues` da tela Usage (PER-29, parte 3).

Router próprio, atrás de Bearer ou cookie de sessão (`http_auth.auth_dependency`). Só lê o SQLite (rotas `def`, no
threadpool) e não fala com o Temporal.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from software_factory.http_auth import auth_dependency
from software_factory.ui import reads
from software_factory.ui.assemble import iso
from software_factory.ui.http_api import WINDOW_ALERT, UiBackend
from software_factory.ui.reads import IssueRow
from software_factory.ui.usage import (
    DEFAULT_PERIOD,
    UsageFilter,
    apply_filter,
    by_kind,
    by_project,
    cards,
    cost_stats,
    issue_rows,
    options,
    resolve_period,
    token_mix,
)
from software_factory.ui.usage_reads import (
    UsageSession,
    load_sessions,
    merged_between,
    question_reasons_between,
    questions_between,
    review_rounds_between,
    total_costs,
)
from software_factory.ui.usage_texts import notes, summary, with_drivers


@dataclass
class _Snapshot:
    start: datetime
    end: datetime
    sessions: list[UsageSession]
    issues: dict[str, IssueRow]
    merged: set[str]
    totals: dict[str, float | None]
    rounds: dict[str, int] | None
    questions: dict[str, int]
    reasons: dict[str, list[str | None]]
    window: dict | None


def _window(sample) -> dict | None:
    if sample is None:
        return None
    return {
        "utilization": sample.last,
        "resets_at": iso(datetime.fromtimestamp(sample.resets_at, UTC)),
        "alert": sample.last >= WINDOW_ALERT,
        "alert_at": WINDOW_ALERT,
    }


def build_usage_router(token: str, backend: UiBackend) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])

    def snapshot(period: str, from_: str | None, to: str | None) -> _Snapshot:
        now = backend.clock()
        try:
            start, end = resolve_period(period, from_, to, now)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        with reads.readonly(backend.db_path) as conn:
            sessions = load_sessions(conn, start, end)
            merged = merged_between(conn, start, end)
            return _Snapshot(
                start=start,
                end=end,
                sessions=sessions,
                issues=reads.load_issues(conn, {s.issue_id for s in sessions} | merged),
                merged=merged,
                totals=total_costs(conn, merged),
                rounds=review_rounds_between(conn, start, end),
                questions=questions_between(conn, start, end),
                reasons=question_reasons_between(conn, start, end),
                window=_window(reads.latest_window(conn, "claude", now)),
            )

    @router.get("/usage")
    def usage(
        project: str | None = None,
        type_: str | None = Query(None, alias="type"),
        epic: str | None = None,
        period: str = DEFAULT_PERIOD,
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
    ) -> dict[str, Any]:
        data = snapshot(period, from_, to)
        f = UsageFilter(project, type_, epic)
        chosen = apply_filter(data.sessions, data.issues, f)
        return {
            "period": {"start": iso(data.start), "end": iso(data.end)},
            "cards": cards(chosen, data.issues, f, data.merged, data.totals, data.window),
            "by_project": by_project(chosen, data.issues),
            "by_kind": by_kind(chosen),
            "token_mix": token_mix(chosen),
            "options": options(data.sessions, data.issues),
            "summary": summary(chosen, data.issues),
            "notes": notes(chosen),
        }

    @router.get("/usage/issues")
    def usage_issues(
        project: str | None = None,
        type_: str | None = Query(None, alias="type"),
        epic: str | None = None,
        period: str = DEFAULT_PERIOD,
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(25, ge=1, le=100),
    ) -> dict[str, Any]:
        data = snapshot(period, from_, to)
        chosen = apply_filter(data.sessions, data.issues, UsageFilter(project, type_, epic))
        rows = issue_rows(chosen, data.issues, data.rounds, data.questions)
        offset = (page - 1) * page_size
        return {
            "items": with_drivers(rows[offset : offset + page_size], chosen, data.reasons),
            "total": len(rows),
            "page": page,
            "page_size": page_size,
            "median_usd": cost_stats(chosen)["median_usd"],
        }

    return router
