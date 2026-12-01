"""Início dos workflows de issue, compartilhado pelo webhook e pela reconciliação."""

import logging
from collections.abc import Callable
from typing import Any

from temporalio.exceptions import WorkflowAlreadyStartedError

from software_factory.orchestration.cancel_workflow import CancelIssueWorkflow
from software_factory.orchestration.cancellation import (
    CANCEL_WORKFLOW_PREFIX,
    PAUSE_WORKFLOW_PREFIX,
)
from software_factory.orchestration.implement_workflow import ImplementIssueWorkflow
from software_factory.orchestration.models import PlanIssueInput, UnblockInput
from software_factory.orchestration.pause_workflow import PauseIssueWorkflow
from software_factory.orchestration.review_workflow import ReviewIssueWorkflow
from software_factory.orchestration.workflow import PlanIssueWorkflow

logger = logging.getLogger(__name__)

KIND_PLAN = "plan"
KIND_IMPLEMENT = "implement"
KIND_REVIEW = "review"

# kind → (método run do workflow, prefixo do id)
ISSUE_WORKFLOWS: dict[str, tuple[Callable, str]] = {
    KIND_PLAN: (PlanIssueWorkflow.run, "plan-issue"),
    KIND_IMPLEMENT: (ImplementIssueWorkflow.run, "implement-issue"),
    KIND_REVIEW: (ReviewIssueWorkflow.run, "review-issue"),
}


def issue_workflow_id(kind: str, issue_id: str) -> str:
    return f"{ISSUE_WORKFLOWS[kind][1]}-{issue_id}"


async def start_issue_workflow(
    client: Any, task_queue: str, kind: str, issue: PlanIssueInput, context: str = ""
) -> bool:
    """Inicia o workflow `kind` da issue; False se já há um rodando para ela."""
    workflow_run = ISSUE_WORKFLOWS[kind][0]
    workflow_id = issue_workflow_id(kind, issue.issue_id)
    try:
        await client.start_workflow(workflow_run, issue, id=workflow_id, task_queue=task_queue)
    except WorkflowAlreadyStartedError:
        logger.info("workflow %s já em execução; %s", workflow_id, context)
        return False
    logger.info(
        "workflow %s iniciado: %s %r; %s", workflow_id, issue.identifier, issue.title, context
    )
    return True


async def start_cancel_workflow(
    client: Any, task_queue: str, issue: PlanIssueInput, context: str = ""
) -> bool:
    """Inicia o cancelamento da issue; False se já há um rodando para ela."""
    return await _start_control_workflow(
        client, task_queue, CancelIssueWorkflow.run, CANCEL_WORKFLOW_PREFIX, issue, context
    )


async def start_pause_workflow(
    client: Any, task_queue: str, issue: PlanIssueInput, context: str = ""
) -> bool:
    """Inicia a pausa da issue; False se já há uma rodando para ela."""
    return await _start_control_workflow(
        client, task_queue, PauseIssueWorkflow.run, PAUSE_WORKFLOW_PREFIX, issue, context
    )


async def _start_control_workflow(
    client: Any,
    task_queue: str,
    workflow_run: Callable,
    prefix: str,
    issue: PlanIssueInput,
    context: str,
) -> bool:
    workflow_id = f"{prefix}-{issue.issue_id}"
    try:
        await client.start_workflow(workflow_run, issue, id=workflow_id, task_queue=task_queue)
    except WorkflowAlreadyStartedError:
        logger.info("workflow %s já em execução; %s", workflow_id, context)
        return False
    logger.info(
        "workflow %s iniciado: %s %r; %s", workflow_id, issue.identifier, issue.title, context
    )
    return True


async def start_unblock_workflow(
    client: Any,
    task_queue: str,
    issue_id: str,
    trigger_labels: tuple[str, ...],
    context: str = "",
) -> bool:
    """Inicia o desbloqueio dos dependentes de `issue_id`; False se já há um rodando."""
    # Import tardio: unblock_workflow → reconcile_workflow → dispatch (ciclo).
    from software_factory.orchestration.unblock_workflow import (
        UNBLOCK_WORKFLOW_PREFIX,
        UnblockDependentsWorkflow,
    )

    workflow_id = f"{UNBLOCK_WORKFLOW_PREFIX}-{issue_id}"
    try:
        await client.start_workflow(
            UnblockDependentsWorkflow.run,
            UnblockInput(issue_id, trigger_labels),
            id=workflow_id,
            task_queue=task_queue,
        )
    except WorkflowAlreadyStartedError:
        logger.info("workflow %s já em execução; %s", workflow_id, context)
        return False
    logger.info("workflow %s iniciado; %s", workflow_id, context)
    return True
