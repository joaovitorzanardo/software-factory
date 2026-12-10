"""Fixtures da API de leitura da UI (PER-29): banco montado com os stores de escrita e um client
falso do visibility do Temporal."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

from temporalio.client import WorkflowExecutionStatus
from temporalio.common import SearchAttributePair, TypedSearchAttributes

from software_factory.orchestration import issue_state
from software_factory.orchestration.event_store import EventStore
from software_factory.orchestration.log_store import (
    LogStore,
    SessionLogEnd,
    SessionLogStart,
    SessionStatus,
    TestRunEnd,
    TestRunStart,
    TestRunStatus,
)
from software_factory.orchestration.metadata import IssueSnapshot, ProjectSnapshot
from software_factory.orchestration.metadata_store import MetadataStore
from software_factory.orchestration.models import EventKind, ExecutionEvent, PullRecord, RepoTarget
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
    failover_from: str | None = None,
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
        failover_from=failover_from,
        kind=kind,
        round=round,
    )


def record_sessions(path: str, *records: SessionRecord) -> None:
    store = TokenStore(path)
    for record in records:
        store.record(record)


@dataclass(frozen=True)
class IssueSeed:
    snapshot: IssueSnapshot
    target: RepoTarget | None = None
    now: str = "2026-12-05T09:00:00+00:00"
    started: bool = True
    pull: PullRecord | None = None
    blocked_by: tuple[str, ...] | None = None


def issue_snapshot(
    issue_id: str = "abc",
    identifier: str = "PER-1",
    title: str = "Uma issue",
    *,
    project: ProjectSnapshot | None = ProjectSnapshot("p1", "Proj", "PER", None, None),
    type: str | None = "feature",
    epic: tuple[str, str] | None = None,
    repo: str | None = None,
    default_branch: str = "main",
    now: str = "2026-12-05T09:00:00+00:00",
    pull: PullRecord | None = None,
    blocked_by: tuple[str, ...] | None = None,
) -> IssueSeed:
    snapshot = IssueSnapshot(
        issue_id=issue_id,
        identifier=identifier,
        title=title,
        url=f"https://linear.app/x/issue/{identifier}",
        project=project,
        epic_id="e1" if epic else None,
        epic_identifier=epic[0] if epic else None,
        epic_title=epic[1] if epic else None,
        type=type,
        priority=None,
        priority_label=None,
    )
    target = RepoTarget(repo, "make test", default_branch=default_branch) if repo else None
    return IssueSeed(snapshot, target, now, True, pull, blocked_by)


def question_event(
    key: str,
    issue_id: str = "abc",
    *,
    kind: str = EventKind.QUESTION.value,
    workflow_id: str | None = None,
    created_at: str = "2026-12-05T10:00:00+00:00",
    reason: str | None = "decision",
    text: str = "Qual caminho?",
    files: tuple[str, ...] = (),
    question_key: str | None = None,
    sha: str | None = None,
    expires_at: str | None = None,
) -> ExecutionEvent:
    return ExecutionEvent(
        key=key,
        issue_id=issue_id,
        workflow_id=workflow_id or f"implement-issue-{issue_id}",
        run_id="r1",
        level="WARNING",
        kind=kind,
        text=text,
        created_at=created_at,
        reason=reason,
        comment_id=f"c-{key}",
        expires_at=expires_at,
        files=files,
        question_key=question_key,
        sha=sha,
    )


def seed(
    path: str,
    *,
    issues: Iterable[IssueSeed] = (),
    sessions: Iterable[SessionRecord] = (),
    events: Iterable[ExecutionEvent] = (),
    tests: Iterable[tuple[TestRunStart, TestRunEnd | None]] = (),
    logs: Iterable[tuple[SessionLogStart, SessionLogEnd | None]] = (),
    merges: Iterable[tuple[str, str, str]] = (),
) -> None:
    """Monta o banco de fixture com os stores de escrita (só nos testes)."""
    tokens = TokenStore(path)
    metadata = MetadataStore(path)
    event_store = EventStore(path)
    log_store = LogStore(path)
    for item in issues:
        if item.snapshot.project:
            metadata.upsert_project(item.snapshot.project, item.target, (), item.now)
        metadata.upsert_issue(item.snapshot, item.target, item.blocked_by, item.started, item.now)
        if item.pull:
            metadata.record_pull(item.pull, item.now)
    for record in sessions:
        tokens.record(record)
    for event in events:
        event_store.record(event)
    for start, end in tests:
        log_store.start_test_run(start)
        if end:
            log_store.finish_test_run(end)
    for start, end in logs:
        log_store.start_session(start)
        if end:
            log_store.finish_session(end)
    for issue_id, identifier, recorded_at in merges:
        tokens.record_merge(issue_id, identifier, recorded_at)


def test_run(
    key: str,
    issue_id: str = "abc",
    *,
    stage: str = "implement",
    run_id: str = "r1",
    started_at: str = "2026-12-05T10:00:00+00:00",
    finished_at: str | None = "2026-12-05T10:05:00+00:00",
    status: TestRunStatus = TestRunStatus.FAILED,
    exit_code: int | None = 1,
    failing_count: int | None = 2,
    failure_summary: str | None = "2 testes falharam",
    log_path: str | None = None,
    round: int | None = None,
) -> tuple[TestRunStart, TestRunEnd | None]:
    workflow_id = f"{stage}-issue-{issue_id}"
    start = TestRunStart(
        key, issue_id, stage, workflow_id, run_id, "run_tests", 1, "make test", started_at, log_path,
        round,
    )
    if finished_at is None:
        return start, None
    end = TestRunEnd(
        key, finished_at, 300.0, status, exit_code, failing_count, failure_summary, log_path
    )
    return start, end


test_run.__test__ = False  # não é teste para o unittest/pytest


def session_log(
    key: str,
    issue_id: str = "abc",
    *,
    stage: str = "implement",
    run_id: str = "r1",
    activity: str = "implement_issue",
    kind: str = "implement",
    round: int | None = None,
    provider: str = "claude",
    model: str | None = "claude-opus-5-5",
    started_at: str = "2026-12-05T10:00:00+00:00",
    finished_at: str | None = "2026-12-05T10:10:00+00:00",
    status: SessionStatus = SessionStatus.COMPLETED,
    log_path: str | None = None,
    raw_path: str | None = None,
    skills: tuple[str, ...] = (),
    outputs: tuple[str, ...] = (),
    error: str | None = None,
) -> tuple[SessionLogStart, SessionLogEnd | None]:
    workflow_id = f"{stage}-issue-{issue_id}"
    start = SessionLogStart(
        key, issue_id, stage, workflow_id, run_id, activity, 1, kind, round, provider, model,
        started_at, log_path, raw_path,
    )  # fmt: skip
    if finished_at is None:
        return start, None
    end = SessionLogEnd(key, finished_at, status, log_path, raw_path, skills, outputs, None, error)
    return start, end
