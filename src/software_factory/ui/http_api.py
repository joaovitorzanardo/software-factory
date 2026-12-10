"""Rotas `GET /api/...` da UI (PER-29), atrás de Bearer ou cookie de sessão (`http_auth.auth_dependency`).

Rotas `def` rodam no threadpool (SQLite); as que falam com o Temporal são `async` e levam o SQLite
para `asyncio.to_thread`. O client do Temporal é lido de `request.app.state.temporal` a cada
requisição, porque o lifespan o cria depois de `create_private_app`.
"""

import asyncio
import gzip
import logging
import re
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from software_factory.http_auth import auth_dependency
from software_factory.orchestration import issue_view
from software_factory.orchestration.issue_view import derive_issue_view
from software_factory.orchestration.log_reader import read_log
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui import reads
from software_factory.ui.assemble import (
    OVERVIEW_ACTIVE_STATES,
    SORTS,
    active_between,
    build_items,
    detail_cards,
    iso,
    run_tree,
    expanded_json,
    needs_you_json,
    paginate,
    parse_period,
    project_json,
    row_json,
    select,
    sort_items,
    type_options,
    window_json,
)
from software_factory.ui.collect import collect
from software_factory.ui.state_texts import window_text
from software_factory.ui.temporal_reads import (
    TemporalUnavailable,
    ping,
    runs_for_issue,
    runs_for_issues,
)

logger = logging.getLogger(__name__)
# `.gz` truncado ou corrompido (gzip interrompido no meio): o log vira "acabou", nunca 500.
_BROKEN_GZIP = (EOFError, gzip.BadGzipFile, zlib.error)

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
# Sessão `running` com o log sem escrita há mais que isto: o worker caiu sem fechar o log.
STALE_AFTER = timedelta(minutes=10)
# Linhas do log por chamada da rota `/log`.
LOG_PAGE_LINES = 2000
_DOWNLOAD_CHUNK = 1 << 16
_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")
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


def _log_files(log_dir: str, log_path: str) -> tuple[Path, Path] | None:
    """`(.jsonl, .gz)` do log legível, ou `None` se algum dos dois cai fora do `log_dir`."""
    root = Path(log_dir).resolve()
    base = Path(log_path.removesuffix(".gz")).resolve()
    gz = Path(log_path.removesuffix(".gz") + ".gz").resolve()
    if not base.is_relative_to(root) or not gz.is_relative_to(root):
        return None
    return base, gz


def _is_stale(header: dict, log_dir: str, now: datetime) -> bool:
    if header["status"] != "running" or not header["log_path"]:
        return False
    files = _log_files(log_dir, header["log_path"])
    if files is None:
        return True
    for path in files:
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        except FileNotFoundError:
            continue
        return now - mtime > STALE_AFTER
    return True  # running sem arquivo nenhum


def _stream(fh: BinaryIO) -> Iterator[bytes]:
    with fh:
        try:
            while chunk := fh.read(_DOWNLOAD_CHUNK):
                yield chunk
        except _BROKEN_GZIP:
            logger.warning("log .gz corrompido no download; enviado só o que deu para ler")


def _namespace(temporal: Any) -> str:
    return getattr(temporal, "namespace", None) or "default"


def build_router(token: str, backend: UiBackend) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])

    def full_row(item, now: datetime, temporal: Any) -> dict[str, Any]:
        return {
            **row_json(item, now),
            **expanded_json(item, backend.temporal_ui_url, _namespace(temporal), now),
        }

    @router.get("/header")
    def header() -> dict[str, Any]:
        with reads.readonly(backend.db_path) as conn:
            sample = reads.latest_window(conn, "claude", backend.clock())
            needs_you = reads.open_question_count(conn)
            linear_url = reads.linear_workspace_url(conn)
        window = None
        if sample is not None:
            window = {
                "utilization": sample.last,
                "resets_at": iso(datetime.fromtimestamp(sample.resets_at, UTC)),
                "alert": sample.last >= WINDOW_ALERT,
            }
        return {"window": window, "needs_you_count": needs_you, "linear_url": linear_url}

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
        sort: str = "updated",
    ) -> dict[str, Any]:
        now = backend.clock()
        unknown = sorted(set(state or ()) - STATES)
        if unknown:
            raise HTTPException(422, f"state desconhecido: {', '.join(unknown)}")
        if sort not in SORTS:
            raise HTTPException(422, f"sort deve ser um de {', '.join(SORTS)}")
        try:
            start, end = parse_period(period, from_, to, now)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        temporal = request.app.state.temporal
        collected = await collect(backend.db_path, temporal, start, now)
        chosen = sort_items(
            select(collected.items, start, end, frozenset(state) if state else None, type_), sort
        )
        return {
            "items": [full_row(item, now, temporal) for item in paginate(chosen, page, page_size)],
            "total": len(chosen),
            "page": page,
            "page_size": page_size,
            "options": {"types": type_options(select(collected.items, start, end, None, None))},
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
            "questions": questions,
            "issues": issues,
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
            # Com o Temporal fora não há runs: `answerable` fica false (a ação daria 503).
            "needs_you": needs_you_json(
                sqlite["questions"],
                sqlite["issues"],
                {item.issue_id: item.runs for item in collected.items},
                now,
            ),
            "cards": {
                "active_issues": active_issues,
                "merges": sqlite["merges"],
                "cost": sqlite["cost"],
            },
            "active": [full_row(item, now, temporal) for item in active],
            "temporal_available": collected.temporal_available,
            "truncated": collected.truncated,
        }

    def find(ref: str) -> reads.IssueRow | None:
        with reads.readonly(backend.db_path) as conn:
            return reads.find_issue(conn, ref)

    def detail_reads(issue_id: str) -> dict[str, Any]:
        with reads.readonly(backend.db_path) as conn:
            activity = reads.activity_times(conn)
            failures = reads.last_event(conn, "failure")
            tests = reads.last_tests(conn)
            return {
                "usage": reads.load_usage(conn, [issue_id]),
                "activity": {k: v for k, v in activity.items() if k == issue_id},
                "questions": [q for q in reads.open_questions(conn) if q["issue_id"] == issue_id],
                "failures": {k: v for k, v in failures.items() if k == issue_id},
                "tests": {k: v for k, v in tests.items() if k == issue_id},
                "sessions": reads.session_nodes(conn, issue_id),
                "test_nodes": reads.test_nodes(conn, issue_id),
                "running": {
                    k: v for k, v in reads.running_providers(conn).items() if k == issue_id
                },
            }

    @router.get("/executions/{ref}")
    async def execution_detail(request: Request, ref: str) -> dict[str, Any]:
        now = backend.clock()
        issue = await asyncio.to_thread(find, ref)
        if issue is None:
            raise HTTPException(404, "issue não encontrada")
        temporal = request.app.state.temporal
        try:
            runs = await runs_for_issue(temporal, issue.issue_id)
            temporal_available = True
        except TemporalUnavailable:
            runs, temporal_available = [], False
        data = await asyncio.to_thread(detail_reads, issue.issue_id)
        (item,) = build_items(
            {issue.issue_id: issue}, data["usage"], {issue.issue_id: runs} if runs else {},
            data["activity"], data["questions"], data["failures"], data["tests"], now,
            running=data["running"],
        )  # fmt: skip
        view = item.view
        started_at = issue.started_at or (iso(runs[0].execution.started_at) if runs else None)
        running = view is not None and view.state in (
            issue_view.STATE_RUNNING,
            issue_view.STATE_WAITING,
        )
        header = {
            **full_row(item, now, temporal),
            "epic": {"identifier": issue.epic_identifier, "title": issue.epic_title}
            if issue.epic_identifier
            else None,
            "started_at": started_at,
            "running_for_s": (now - view.since).total_seconds() if running else None,
        }
        return {
            "header": header,
            "cards": detail_cards(item, data["sessions"], now),
            "runs": run_tree(runs, data["sessions"], data["test_nodes"], now),
            "temporal_available": temporal_available,
        }

    def session_data(key: str) -> tuple[dict, reads.IssueRow | None] | None:
        with reads.readonly(backend.db_path) as conn:
            header = reads.session_header(conn, key)
            if header is None:
                return None
            issue_id = header["issue_id"]
            issue = reads.load_issues(conn, [issue_id]).get(issue_id) if issue_id else None
            return header, issue

    def require_session(key: str) -> tuple[dict, reads.IssueRow | None]:
        found = session_data(key)
        if found is None:
            raise HTTPException(404, "sessão não encontrada")
        return found

    @router.get("/sessions/{key}")
    def session(key: str) -> dict[str, Any]:
        now = backend.clock()
        header, issue = require_session(key)
        data = {k: v for k, v in header.items() if k not in ("log_path", "windows", "window_provider")}
        window = window_json(header.get("window_provider"), header.get("windows") or [])
        data["window"] = window
        data["window_text"] = window_text(window["provider"], window["share"]) if window else None
        tokens = data.pop("tokens")
        cost = data.pop("cost_usd")
        data["tokens"] = reads.tokens_json(tokens, cost) if tokens is not None else None
        if _is_stale(header, backend.log_dir, now):
            data["status"] = "stale"
        start = reads.parse_iso(header["started_at"])
        end = reads.parse_iso(header["finished_at"])
        if end is None and header["status"] == "running":
            end = now
        data["duration_s"] = (end - start).total_seconds() if start and end else None
        data["issue"] = {
            "identifier": issue.identifier if issue else header["issue_id"],
            "title": issue.title if issue else None,
        }
        return data

    @router.get("/sessions/{key}/log")
    def session_log(key: str, cursor: int = Query(0, ge=0)) -> dict[str, Any]:
        header, _ = require_session(key)
        if not header["log_path"]:
            return {"lines": [], "next_cursor": 0, "done": True}
        limit = LOG_PAGE_LINES
        try:
            chunk = read_log(backend.log_dir, header["log_path"], cursor, limit)
        except ValueError:
            raise HTTPException(404, "log não encontrado") from None
        except _BROKEN_GZIP:
            logger.warning("log .gz corrompido: %s", key)
            return {"lines": [], "next_cursor": cursor, "done": True}
        # Sessão encerrada ou morta cujo `.jsonl` nunca virou `.gz` (worker caiu, gzip falhou): sem
        # isto o front faria polling para sempre. Página cheia ainda pode ter linha depois dela.
        ended = header["status"] != "running" or _is_stale(header, backend.log_dir, backend.clock())
        done = chunk.done or (ended and len(chunk.lines) < limit)
        return {"lines": chunk.lines, "next_cursor": chunk.next_offset, "done": done}

    @router.get("/sessions/{key}/log/download")
    def session_log_download(key: str) -> StreamingResponse:
        header, issue = require_session(key)
        files = _log_files(backend.log_dir, header["log_path"]) if header["log_path"] else None
        if files is None:
            raise HTTPException(404, "log não encontrado")
        base, gz = files
        try:
            fh: BinaryIO = open(base, "rb")
        except FileNotFoundError:
            try:
                fh = gzip.open(gz, "rb")
            except FileNotFoundError:
                raise HTTPException(404, "log não encontrado") from None
        identifier = issue.identifier if issue else (header["issue_id"] or "sessao")
        name = f"{identifier}-{header['activity'] or 'sessao'}-{key[:8]}.jsonl"
        name = _UNSAFE_FILENAME.sub("_", name)
        return StreamingResponse(
            _stream(fh),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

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
