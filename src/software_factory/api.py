import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError

from software_factory import __version__
from software_factory.config import Settings
from software_factory.http_auth import build_session_router
from software_factory.linear.client import LinearClient
from software_factory.linear.webhook import router as linear_router
from software_factory.orchestration.models import ReconcileInput
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.providers.http_api import ProvidersBackend, build_router
from software_factory.ui.actions_api import build_actions_router
from software_factory.ui.http_api import UiBackend
from software_factory.ui.http_api import build_router as build_ui_router
from software_factory.ui.projects_api import UpNext, build_projects_router
from software_factory.ui.spa import mount_spa
from software_factory.ui.usage_http import build_usage_router
from software_factory.orchestration.reconcile_workflow import (
    RECONCILE_WORKFLOW_ID,
    ReconcileIssuesWorkflow,
)

logger = logging.getLogger(__name__)


async def start_reconcile(client: Any, settings: Settings) -> None:
    """Inicia a varredura de issues perdidas com o servidor fora; falha não impede a subida."""
    try:
        await client.start_workflow(
            ReconcileIssuesWorkflow.run,
            ReconcileInput(trigger_labels=tuple(sorted(settings.trigger_labels))),
            id=RECONCILE_WORKFLOW_ID,
            task_queue=settings.task_queue,
        )
    except WorkflowAlreadyStartedError:
        logger.info("reconciliação %s já em execução", RECONCILE_WORKFLOW_ID)
    except Exception:
        logger.exception("falha ao iniciar a reconciliação %s", RECONCILE_WORKFLOW_ID)
    else:
        logger.info("reconciliação %s iniciada", RECONCILE_WORKFLOW_ID)


def create_app(
    settings: Settings | None = None,
    temporal_client: Any = None,
    webhook_store: WebhookStore | None = None,
) -> FastAPI:
    """App público (túnel): só o webhook do Linear e `/health`; reconcilia ao subir."""
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if app.state.temporal is None:
            app.state.temporal = await Client.connect(settings.temporal_address)
        await start_reconcile(app.state.temporal, settings)
        yield

    app = FastAPI(
        title="software-factory",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.temporal = temporal_client
    app.state.webhook_store = webhook_store or WebhookStore(settings.token_usage_db)
    app.include_router(linear_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def create_private_app(
    settings: Settings,
    temporal_client: Any = None,
    providers_backend: ProvidersBackend | None = None,
    webhook_store: WebhookStore | None = None,
    ui_backend: UiBackend | None = None,
    linear_client: LinearClient | None = None,
) -> FastAPI:
    """App privado (só local): sessão, `/api/*` da UI e dos provedores; sem webhook nem reconciliação."""
    token = settings.api_token
    if token is None:
        raise ValueError("FACTORY_API_TOKEN ausente: API privada desligada")
    # Montado já aqui: credencial do ambiente inválida (CODEX_AUTH_FILE) falha na subida.
    providers_backend = providers_backend or ProvidersBackend.from_settings(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if app.state.temporal is None:
            app.state.temporal = await Client.connect(settings.temporal_address)
        yield

    app = FastAPI(
        title="software-factory (privado)",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.temporal = temporal_client
    app.state.webhook_store = webhook_store or WebhookStore(settings.token_usage_db)
    ui_backend = ui_backend or UiBackend(
        db_path=settings.token_usage_db,
        log_dir=settings.log_dir,
        temporal_ui_url=settings.temporal_ui_url,
        webhook_store=app.state.webhook_store,
    )
    app.include_router(build_session_router(token))
    app.include_router(build_router(token, providers_backend))
    app.include_router(build_ui_router(token, ui_backend))
    app.include_router(build_projects_router(token, ui_backend, UpNext.from_settings(settings)))
    app.include_router(build_usage_router(token, ui_backend))
    if linear_client is None and settings.linear_api_key:
        linear_client = LinearClient(settings.linear_api_key)
    app.include_router(build_actions_router(token, ui_backend, linear_client))
    mount_spa(app, settings.ui_dist_dir)
    return app
