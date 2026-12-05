"""Rotas `GET /api/...` da UI (PER-29), atrás do Bearer de `FACTORY_API_TOKEN`.

Rotas `def` rodam no threadpool (SQLite); as que falam com o Temporal são `async` e levam o SQLite
para `asyncio.to_thread`. O client do Temporal é lido de `request.app.state.temporal` a cada
requisição, porque o lifespan o cria depois de `create_app`.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from software_factory.http_auth import bearer_dependency
from software_factory.orchestration import issue_view
from software_factory.orchestration.issue_view import derive_issue_view
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui import reads
from software_factory.ui.assemble import (
    OVERVIEW_ACTIVE_STATES,
    active_between,
    expanded_json,
    needs_you_json,
    paginate,
    parse_period,
    project_json,
    row_json,
    select,
)
from software_factory.ui.collect import collect
from software_factory.ui.temporal_reads import TemporalUnavailable, ping, runs_for_issues

STATES = frozenset(
    {
        issue_view.STATE_WAITING,
        issue_view.STATE_RUNNING,
        issue_view.STATE_MERGED,
        issue_view.STATE_STOPPED,
        issue_view.STATE_FAILED,
        issue_view.STATE_QUEUED,
        issue_view.STATE_IDLE,
        issue_view.STATE_LEGACY,
    }
)
WINDOW_ALERT = 0.8
WEEK = timedelta(days=7)
WEBHOOK_RECENT = timedelta(hours=24)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class UiBackend:
    db_path: str
    log_dir: str
    temporal_ui_url: str
    webhook_store: WebhookStore
    clock: Callable[[], datetime] = field(default=_now)


def iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def _namespace(temporal: Any) -> str:
    return getattr(temporal, "namespace", None) or "default"


def build_router(token: str, backend: UiBackend) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(bearer_dependency(token))])

    def full_row(item, now: datetime, temporal: Any) -> dict[str, Any]:
        return {
            **row_json(item, now),
            **expanded_json(item, backend.temporal_ui_url, _namespace(temporal)),
        }

    @router.get("/header")
    def header() -> dict[str, Any]:
        with reads.readonly(backend.db_path) as conn:
            sample = reads.latest_window(conn, "claude", backend.clock())
        if sample is None:
            return {"window": None}
        return {
            "window": {
                "utilization": sample.last,
                "resets_at": iso(datetime.fromtimestamp(sample.resets_at, UTC)),
                "alert": sample.last >= WINDOW_ALERT,
            }
        }

    def workspace() -> tuple[int, int]:
        with reads.readonly(backend.db_path) as conn:
            return reads.workspace_counts(conn)

    @router.get("/health")
    async def health(request: Request) -> dict[str, Any]:
        now = backend.clock()
        temporal_ok = await ping(request.app.state.temporal)
        last = await asyncio.to_thread(backend.webhook_store.last_received)
        projects, sessions = await asyncio.to_thread(workspace)
        return {
            "temporal": "ok" if temporal_ok else "unreachable",
            "linear_webhook": {
                "last_received_at": iso(last),
                "recent": last is not None and now - last <= WEBHOOK_RECENT,
            },
            "workspace": {"projects": projects, "new": projects == 0 and sessions == 0},
        }

    @router.get("/executions")
    async def executions(
        request: Request,
        state: list[str] | None = Query(None),
        type_: str | None = Query(None, alias="type"),
        period: str = "week",
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(25, ge=1, le=100),
    ) -> dict[str, Any]:
        now = backend.clock()
        unknown = sorted(set(state or ()) - STATES)
        if unknown:
            raise HTTPException(422, f"state desconhecido: {', '.join(unknown)}")
        try:
            start, end = parse_period(period, from_, to, now)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        temporal = request.app.state.temporal
        collected = await collect(backend.db_path, temporal, start, now)
        chosen = select(collected.items, start, end, frozenset(state) if state else None, type_)
        return {
            "items": [full_row(item, now, temporal) for item in paginate(chosen, page, page_size)],
            "total": len(chosen),
            "page": page,
            "page_size": page_size,
            "temporal_available": collected.temporal_available,
            "truncated": collected.truncated,
        }

    def overview_reads(now: datetime) -> dict[str, Any]:
        bounds = [iso(now - 2 * WEEK), iso(now - WEEK), iso(now)]
        with reads.readonly(backend.db_path) as conn:
            merges = [reads.merges_between(conn, bounds[i], bounds[i + 1]) for i in (1, 0)]
            costs = [reads.cost_between(conn, bounds[i], bounds[i + 1]) for i in (1, 0)]
            questions = reads.open_questions(conn)
            issues = reads.load_issues(conn, {q["issue_id"] for q in questions})
        return {
            "merges": {"current": merges[0], "previous": merges[1]},
            "cost": {
                "current": reads.tokens_json(*costs[0]),
                "previous": reads.tokens_json(*costs[1]),
            },
            "needs_you": needs_you_json(questions, issues),
        }

    @router.get("/overview")
    async def overview(request: Request) -> dict[str, Any]:
        now = backend.clock()
        temporal = request.app.state.temporal
        collected = await collect(backend.db_path, temporal, now - 2 * WEEK, now)
        sqlite = await asyncio.to_thread(overview_reads, now)
        if collected.temporal_available:
            runs = {item.issue_id: item.runs for item in collected.items if item.runs}
            active_issues = {
                "current": active_between(runs, now - WEEK, now),
                "previous": active_between(runs, now - 2 * WEEK, now - WEEK),
            }
        else:
            active_issues = {"current": None, "previous": None}
        active = sorted(
            (i for i in collected.items if i.view and i.view.state in OVERVIEW_ACTIVE_STATES),
            key=lambda item: item.updated_at,
            reverse=True,
        )
        return {
            "needs_you": sqlite["needs_you"],
            "cards": {
                "active_issues": active_issues,
                "merges": sqlite["merges"],
                "cost": sqlite["cost"],
            },
            "active": [full_row(item, now, temporal) for item in active],
            "temporal_available": collected.temporal_available,
            "truncated": collected.truncated,
        }

    def search_rows(q: str) -> list[reads.IssueRow]:
        with reads.readonly(backend.db_path) as conn:
            return reads.search_issues(conn, q)

    @router.get("/search")
    async def search(request: Request, q: str = Query(..., min_length=1)) -> dict[str, Any]:
        now = backend.clock()
        found = await asyncio.to_thread(search_rows, q)
        try:
            runs = await runs_for_issues(request.app.state.temporal, [i.issue_id for i in found])
        except TemporalUnavailable:
            runs = {}
        items = []
        for issue in found:
            issue_runs = runs.get(issue.issue_id)
            view = derive_issue_view([r.execution for r in issue_runs], now) if issue_runs else None
            items.append(
                {
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "project": project_json(issue),
                    "state": view.state if view else None,
                }
            )
        return {"items": items}

    return router
