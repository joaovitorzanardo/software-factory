"""Rotas `GET /api/projects` e `GET /api/projects/{project_id}` da UI (PER-29, parte 2), atrás do
Bearer ou cookie de sessão (`http_auth.auth_dependency`).

Rotas `async`: o SQLite vai para `asyncio.to_thread` (uma conexão só leitura por requisição), o
estado das issues sai de `ui.collect.collect` e o "Up next" do Linear, de `UpNext` (cache curto).
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from software_factory.http_auth import auth_dependency
from software_factory.ui import projects_reads, reads
from software_factory.ui.assemble import parse_period, select, type_options
from software_factory.ui.collect import collect
from software_factory.ui.http_api import STATES, UiBackend
from software_factory.ui.projects import SERIES_DAYS, project_cards, project_detail
from software_factory.ui.projects_reads import ProjectRow, SessionCost
from software_factory.ui.up_next import NOT_CONFIGURED, UpNext, up_next_json


@dataclass(frozen=True)
class _ProjectSources:
    projects: dict[str, ProjectRow]
    costs: list[SessionCost]
    merges: dict[str, datetime]
    first_tests: dict[str, str]
    answers: dict[str, list[datetime]]


def _load(db_path: str, costs_since: datetime | None) -> _ProjectSources:
    with reads.readonly(db_path) as conn:
        return _ProjectSources(
            projects=projects_reads.load_projects(conn),
            costs=projects_reads.session_costs(conn, costs_since) if costs_since else [],
            merges=projects_reads.merge_times(conn),
            first_tests=projects_reads.first_test_status(conn),
            answers=projects_reads.answer_times(conn),
        )


def _period(period: str, from_: str | None, to: str | None, now: datetime) -> tuple[datetime, datetime]:
    try:
        return parse_period(period, from_, to, now)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def build_projects_router(token: str, backend: UiBackend, up_next: UpNext | None) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])

    @router.get("/projects")
    async def projects(
        request: Request,
        q: str | None = None,
        state: list[str] | None = Query(None),
        type_: str | None = Query(None, alias="type"),
        period: str = "week",
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
    ) -> dict[str, Any]:
        now = backend.clock()
        unknown = sorted(set(state or ()) - STATES)
        if unknown:
            raise HTTPException(422, f"state desconhecido: {', '.join(unknown)}")
        start, end = _period(period, from_, to, now)
        series_start = datetime.combine(
            now.astimezone(UTC).date() - timedelta(days=SERIES_DAYS - 1), time(), UTC
        )
        sources = await asyncio.to_thread(_load, backend.db_path, min(start, series_start))
        collected = await collect(
            backend.db_path, request.app.state.temporal, start - (end - start), now
        )
        items = project_cards(
            sources.projects, collected.items, sources.costs, sources.merges,
            start=start, end=end, now=now, states=frozenset(state) if state else None,
            type_=type_, q=q, temporal_available=collected.temporal_available,
        )  # fmt: skip
        known = [item for item in collected.items if item.issue.project_id in sources.projects]
        return {
            "items": items,
            "options": {"types": type_options(select(known, start, end, None, None))},
            "temporal_available": collected.temporal_available,
            "truncated": collected.truncated,
        }

    @router.get("/projects/{project_id}")
    async def project(
        request: Request,
        project_id: str,
        period: str = "week",
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
    ) -> dict[str, Any]:
        now = backend.clock()
        start, end = _period(period, from_, to, now)
        sources = await asyncio.to_thread(_load, backend.db_path, None)
        found = sources.projects.get(project_id)
        if found is None:
            raise HTTPException(404, "projeto não encontrado")
        collected = await collect(
            backend.db_path, request.app.state.temporal, start - (end - start), now
        )
        items = [item for item in collected.items if item.issue.project_id == project_id]
        body = project_detail(
            found, items, sources.merges, sources.first_tests, sources.answers,
            start=start, end=end, now=now, temporal_available=collected.temporal_available,
        )  # fmt: skip
        if body["empty"]:
            body["up_next"] = None
        else:
            result = await up_next.get(project_id) if up_next is not None else NOT_CONFIGURED
            body["up_next"] = up_next_json(result, now)
        body["temporal_available"] = collected.temporal_available
        body["truncated"] = collected.truncated
        return body

    return router
