"""Activities que gravam os metadados de projetos e issues (PER-26)."""

import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime

from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.linear.client import LinearClient
from software_factory.orchestration.metadata import fetch_issue_snapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.models import IssueRecordRequest, PullRecord


def _now() -> str:
    return datetime.now(UTC).isoformat()


class MetadataActivities:
    def __init__(
        self, linear: LinearClient, store: MetadataStore, trigger_labels: Iterable[str]
    ) -> None:
        self.linear = linear
        self.store = store
        self.trigger_labels = tuple(trigger_labels)

    @activity.defn
    async def record_issue(self, request: IssueRecordRequest) -> None:
        """Busca a issue no Linear e grava projeto e issue; issue inexistente não tem retry."""
        snapshot = await fetch_issue_snapshot(
            self.linear, request.issue_id, self.trigger_labels
        )
        if snapshot is None:
            raise ApplicationError(
                f"issue {request.issue_id} não encontrada no Linear", non_retryable=True
            )
        now = _now()
        if snapshot.project is not None:
            await asyncio.to_thread(
                self.store.upsert_project,
                snapshot.project,
                request.target,
                self.trigger_labels,
                now,
            )
        await asyncio.to_thread(
            self.store.upsert_issue,
            snapshot,
            request.target,
            request.blocked_by,
            request.started,
            now,
        )

    @activity.defn
    async def record_pull(self, record: PullRecord) -> None:
        """Grava a PR na issue; sem linha da issue só avisa."""
        stored = await asyncio.to_thread(self.store.record_pull, record, _now())
        if not stored:
            activity.logger.warning(
                "PR %s não gravada: issue %s sem metadados", record.url, record.issue_id
            )
