"""Gravação dos metadados da issue (PER-26), para uso dentro de workflows (sem I/O)."""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

from software_factory.orchestration.cancellation import is_cancellation

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import (
        IssueRecordRequest,
        PullRecord,
        RepoTarget,
    )

RECORD_ISSUE_TIMEOUT = timedelta(seconds=60)
RECORD_PULL_TIMEOUT = timedelta(seconds=30)
RECORD_RETRY = RetryPolicy(maximum_attempts=3)


async def record_issue(
    issue_id: str,
    *,
    target: RepoTarget | None = None,
    blocked_by: tuple[str, ...] | None = None,
    started: bool = False,
) -> None:
    """Grava os metadados da issue. Falha vira warning, nunca derruba o workflow; cancelamento
    propaga."""
    try:
        await workflow.execute_activity(
            "record_issue",
            IssueRecordRequest(issue_id, target, blocked_by, started),
            start_to_close_timeout=RECORD_ISSUE_TIMEOUT,
            retry_policy=RECORD_RETRY,
        )
    except ActivityError as error:
        if is_cancellation(error):
            raise
        workflow.logger.warning(
            "metadados da issue %s não gravados: %s", issue_id, error.cause or error
        )


async def record_pull(record: PullRecord) -> None:
    """Grava a PR da issue. Falha vira warning; cancelamento propaga."""
    try:
        await workflow.execute_activity(
            "record_pull",
            record,
            start_to_close_timeout=RECORD_PULL_TIMEOUT,
            retry_policy=RECORD_RETRY,
        )
    except ActivityError as error:
        if is_cancellation(error):
            raise
        workflow.logger.warning(
            "PR da issue %s não gravada: %s", record.issue_id, error.cause or error
        )
