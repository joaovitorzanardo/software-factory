"""Fixtures da API de leitura da UI (PER-29): banco montado com os stores de escrita e um client
falso do visibility do Temporal."""

import re
from datetime import datetime
from types import SimpleNamespace

from temporalio.client import WorkflowExecutionStatus
from temporalio.common import SearchAttributePair, TypedSearchAttributes

from software_factory.orchestration import issue_state
from software_factory.orchestration.token_store import SessionRecord, TokenStore
from software_factory.orchestration.token_usage import SessionUsage, TokenCounts, WindowSample


_IN = re.compile(r"WorkflowId IN \((.*?)\)\s*$", re.S)
_QUOTED = re.compile(r"'((?:[^']|'')*)'")

_ATTRIBUTES = {
    "stage": issue_state.STAGE,
    "activity": issue_state.ACTIVITY,
    "attempt": issue_state.ATTEMPT,
    "waiting": issue_state.WAITING,
    "waiting_reason": issue_state.WAITING_REASON,
    "outcome": issue_state.OUTCOME,
    "identifier": issue_state.IDENTIFIER,
}


def fake_execution(
    workflow_id: str,
    run_id: str = "r1",
    status: WorkflowExecutionStatus | None = WorkflowExecutionStatus.COMPLETED,
    start: datetime | None = None,
    close: datetime | None = None,
    **attrs,
) -> SimpleNamespace:
    """Execução do visibility no formato do SDK (`typed_search_attributes`). `attrs` usa os nomes
    curtos de `_ATTRIBUTES` (stage, activity, attempt, waiting, waiting_reason, outcome)."""
    pairs = [SearchAttributePair(_ATTRIBUTES[name], value) for name, value in attrs.items()]
    return SimpleNamespace(
        id=workflow_id,
        run_id=run_id,
        status=status,
        start_time=start,
        close_time=close,
        typed_search_attributes=TypedSearchAttributes(pairs),
    )


class FakeVisibilityClient:
    """Imita `list_workflows`/`count_workflows` do client do Temporal.

    Consulta com `WorkflowId IN (...)` devolve as execuções desses ids; as demais devolvem
    `selection` (default: todas)."""

    def __init__(
        self,
        executions: list | None = None,
        error: Exception | None = None,
        selection: list | None = None,
    ) -> None:
        self.executions = list(executions or [])
        self.selection = selection
        self.error = error
        self.queries: list[str] = []
        self.namespace = "default"

    async def count_workflows(self, query: str | None = None):
        if self.error:
            raise self.error
        return SimpleNamespace(count=len(self.executions))

    def list_workflows(self, query: str | None = None, **kwargs):
        self.queries.append(query or "")
        return self._iterate(query or "")

    async def _iterate(self, query: str):
        if self.error:
            raise self.error
        found = _IN.search(query)
        if found:
            ids = {m.replace("''", "'") for m in _QUOTED.findall(found.group(1))}
            items = [e for e in self.executions if e.id in ids]
        else:
            items = self.executions if self.selection is None else self.selection
        for execution in items:
            yield execution


def session_record(
    key: str,
    issue_id: str = "abc",
    *,
    stage: str = "implement",
    workflow_id: str | None = None,
    run_id: str = "r1",
    activity: str = "implement_issue",
    recorded_at: str = "2026-12-05T10:00:00+00:00",
    tokens: TokenCounts = TokenCounts(10, 20, 30, 40),
    cost_usd: float | None = 0.5,
    windows: tuple[WindowSample, ...] = (),
    provider: str = "claude",
    kind: str | None = None,
    round: int | None = None,
    complete: bool = True,
    model: str | None = "claude-opus-5-5",
) -> SessionRecord:
    return SessionRecord(
        key=key,
        issue_id=issue_id,
        stage=stage,
        workflow_id=workflow_id or f"{stage}-issue-{issue_id}",
        run_id=run_id,
        activity=activity,
        attempt=1,
        recorded_at=recorded_at,
        usage=SessionUsage(tokens, cost_usd, model, complete, windows),
        provider=provider,
        kind=kind,
        round=round,
    )


def record_sessions(path: str, *records: SessionRecord) -> None:
    store = TokenStore(path)
    for record in records:
        store.record(record)
