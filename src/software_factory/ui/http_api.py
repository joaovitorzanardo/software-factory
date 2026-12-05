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

from fastapi import APIRouter, Depends, Request

from software_factory.http_auth import bearer_dependency
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui import reads
from software_factory.ui.temporal_reads import ping

WINDOW_ALERT = 0.8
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


def build_router(token: str, backend: UiBackend) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(bearer_dependency(token))])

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

    return router
