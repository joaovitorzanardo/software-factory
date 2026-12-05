import asyncio
import logging
import signal
from datetime import timedelta
from typing import Any

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.worker import Worker

from software_factory.config import DEFAULT_TRIGGER_LABELS, FactorySettings
from software_factory.github.app import GitHubApp
from software_factory.github.client import github_clients
from software_factory.linear.client import LinearClient
from software_factory.orchestration.activities import REPO_DIR, SandboxActivities
from software_factory.orchestration.token_activities import TokenUsageActivities
from software_factory.orchestration.event_activities import EventActivities
from software_factory.orchestration.event_store import EventStore
from software_factory.orchestration.metadata_activities import MetadataActivities
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.log_store import LogStore
from software_factory.orchestration.token_store import TokenStore
from software_factory.orchestration.cancel_activities import CancelActivities
from software_factory.orchestration.cancel_workflow import CancelIssueWorkflow
from software_factory.orchestration.github_activities import GitHubActivities
from software_factory.orchestration.implement_workflow import ImplementIssueWorkflow
from software_factory.orchestration.issue_state import register_search_attributes
from software_factory.orchestration.linear_activities import LinearActivities
from software_factory.orchestration.pause_workflow import PauseIssueWorkflow
from software_factory.orchestration.notify_activities import NotifyActivities, UsageAlertNotifier
from software_factory.orchestration.reconcile_activities import ReconcileActivities
from software_factory.orchestration.reconcile_workflow import ReconcileIssuesWorkflow
from software_factory.orchestration.repo_activities import RepoActivities
from software_factory.orchestration.review_activities import ReviewActivities
from software_factory.orchestration.review_workflow import ReviewIssueWorkflow
from software_factory.orchestration.unblock_workflow import UnblockDependentsWorkflow
from software_factory.orchestration.usage_alert_workflow import UsageAlertWorkflow
from software_factory.orchestration.workflow import PlanIssueWorkflow
from software_factory.providers.config_store import MasterKeyMissing, ProviderStore
from software_factory.providers.limit_store import ProviderLimitStore
from software_factory.providers.registry import ProviderRegistry
from software_factory.providers.secrets import SecretDecryptError
from software_factory.providers.session_models import format_models, unpriced_codex_models


# Graça para as activities curtas terminarem no SIGTERM; depois o SDK cancela as sessões, que
# encerram a IA e fazem o checkpoint dentro do `stop_grace_period: 90s` do compose.
WORKER_GRACEFUL_SHUTDOWN = timedelta(seconds=20)


def install_shutdown_handlers(worker: Any, loop: asyncio.AbstractEventLoop) -> None:
    """SIGTERM e SIGINT pedem `worker.shutdown()` uma vez só (o segundo sinal não repete)."""
    tasks: list[asyncio.Task[None]] = []

    def on_signal() -> None:
        if tasks:
            return
        logging.getLogger(__name__).info(
            "desligando o worker: sessões em andamento fazem checkpoint"
        )
        # Referência guardada: a task não é coletada antes de terminar.
        tasks.append(asyncio.ensure_future(worker.shutdown()))

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, on_signal)


def warn_missing_credential(registry: ProviderRegistry, logger: logging.Logger) -> None:
    """Avisa (sem impedir a subida) se o primário salvo não tem credencial; nunca loga o valor."""
    primary = registry.config().primary
    try:
        missing = registry.credential(primary) is None
    except (MasterKeyMissing, SecretDecryptError):
        missing = True
    if missing:
        logger.warning(
            "provedor primário %s sem credencial: as sessões vão falhar até configurá-la "
            "(variável de ambiente ou software-factory-providers set-credential)",
            primary,
        )


def log_session_models(registry: ProviderRegistry, logger: logging.Logger) -> None:
    """Loga o modelo por tipo de sessão de cada provedor e avisa dos modelos do Codex sem preço
    (o custo das sessões deles fica vazio). Só nomes de modelo, nenhum segredo."""
    claude = format_models(None, registry.claude_models) or "padrão do Claude Code"
    codex = format_models(registry.codex_model, registry.codex_models)
    logger.info("modelos por sessão: claude %s; codex %s", claude, codex)
    unpriced = unpriced_codex_models(registry.codex_model, registry.codex_models)
    if unpriced:
        logger.warning("modelos do Codex sem preço (custo fica vazio): %s", ", ".join(unpriced))


async def run_worker(settings: FactorySettings) -> None:
    logger = logging.getLogger(__name__)
    client = await Client.connect(settings.temporal_address)
    await register_search_attributes(client)
    workflows: list[type] = [
        PlanIssueWorkflow,
        ImplementIssueWorkflow,
        ReviewIssueWorkflow,
        ReconcileIssuesWorkflow,
        UnblockDependentsWorkflow,
        CancelIssueWorkflow,
        PauseIssueWorkflow,
    ]
    alert_activities: list = []
    notifier = None
    if settings.alert_email:
        notifier = UsageAlertNotifier(client, settings.task_queue)
        workflows.append(UsageAlertWorkflow)
        alert_activities.append(NotifyActivities(settings.alert_email).send_usage_alert)
    else:
        logger.info("aviso de uso desligado: SMTP_HOST não definida")
    token_store = TokenStore(settings.token_usage_db)
    github_app = GitHubApp(settings.github_app_id, settings.github_app_private_key)
    github_tokens = github_app.installation_token
    clients = github_clients(github_tokens)
    store = ProviderStore(settings.token_usage_db, settings.secret_box())
    registry = ProviderRegistry(
        settings.credentials,
        store,
        REPO_DIR,
        settings.codex_model,
        claude_models=settings.claude_models,
        codex_models=settings.codex_models,
    )
    warn_missing_credential(registry, logger)
    log_session_models(registry, logger)
    activities = SandboxActivities(
        settings,
        github_tokens,
        usage_notifier=notifier,
        token_store=token_store,
        registry=registry,
        limit_store=ProviderLimitStore(settings.token_usage_db),
        log_store=LogStore(settings.token_usage_db),
    )
    tokens = TokenUsageActivities(token_store)
    events = EventActivities(EventStore(settings.token_usage_db))
    review = ReviewActivities(activities)
    linear_client = LinearClient(settings.linear_api_key)
    linear = LinearActivities(linear_client)
    metadata = MetadataActivities(
        linear_client, MetadataStore(settings.token_usage_db), DEFAULT_TRIGGER_LABELS
    )
    reconcile = ReconcileActivities(linear_client, client, settings.task_queue)
    github = GitHubActivities(clients, token_store=token_store)
    cancel = CancelActivities(client)
    repo = RepoActivities(
        linear_client,
        clients,
        settings.confirm_sensitive_files,
        settings.split_limits,
        settings.budget,
    )
    worker = Worker(
        client,
        task_queue=settings.task_queue,
        workflows=workflows,
        activities=[
            activities.create_sandbox,
            activities.clone_repo,
            activities.generate_plan,
            activities.commit_plan,
            activities.clone_branch,
            activities.implement_plan,
            activities.analyze_failure,
            activities.implement_fix,
            activities.run_tests,
            activities.commit_implementation,
            activities.stop_session,
            activities.provider_availability,
            activities.resolve_conflicts,
            activities.kill_sandbox,
            review.review_pull,
            review.implement_review_fix,
            linear.move_issue,
            linear.post_comment,
            linear.upsert_comment,
            linear.create_issue,
            linear.create_sub_issue,
            linear.create_blocks_relation,
            linear.attach_link,
            linear.unfinished_blockers,
            tokens.token_usage_report,
            tokens.stage_spend,
            events.record_event,
            metadata.record_issue,
            metadata.record_pull,
            github.plan_exists,
            github.open_pull_request,
            github.pull_request_info,
            github.merge_pull_request,
            github.rollback_branch,
            github.merged_pull,
            github.sync_branch,
            cancel.stop_issue_workflows,
            reconcile.list_pending_issues,
            reconcile.start_missed_workflow,
            reconcile.list_unblocked_dependents,
            repo.resolve_repo,
            *alert_activities,
        ],
        graceful_shutdown_timeout=WORKER_GRACEFUL_SHUTDOWN,
    )
    install_shutdown_handlers(worker, asyncio.get_running_loop())
    logger.info("worker ouvindo task queue %s", settings.task_queue)
    await worker.run()


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker(FactorySettings.from_env()))


if __name__ == "__main__":
    main()
