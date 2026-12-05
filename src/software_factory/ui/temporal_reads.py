"""Leituras do visibility do Temporal para a UI (PER-29).

A lista de Executions segue a abordagem B do design: uma consulta escolhe as issues do período e
outra traz o histórico completo delas, para o estado e o stepper verem todas as execuções.
"""

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from software_factory.orchestration.dispatch import (
    KIND_IMPLEMENT,
    KIND_PLAN,
    KIND_REVIEW,
    issue_workflow_id,
)
from software_factory.orchestration.implement_workflow import ImplementIssueWorkflow
from software_factory.orchestration.issue_state import OUTCOME
from software_factory.orchestration.issue_view import StageExecution, stage_execution
from software_factory.orchestration.models import OUTCOME_BLOCKED
from software_factory.orchestration.review_workflow import ReviewIssueWorkflow
from software_factory.orchestration.token_usage import stage_for_workflow
from software_factory.orchestration.workflow import PlanIssueWorkflow

STAGE_WORKFLOW_TYPES: tuple[str, ...] = (
    PlanIssueWorkflow.__name__,
    ImplementIssueWorkflow.__name__,
    ReviewIssueWorkflow.__name__,
)
_KINDS = (KIND_PLAN, KIND_IMPLEMENT, KIND_REVIEW)
# Prazo de cada consulta ao visibility: com o Temporal pendurado a rota responde sem ele.
QUERY_TIMEOUT_S = 10.0


class TemporalUnavailable(Exception):
    """O visibility não respondeu (RPC, timeout ou conexão)."""


@dataclass(frozen=True)
class IssueRun:
    issue_id: str
    workflow_id: str
    run_id: str
    execution: StageExecution


@dataclass(frozen=True)
class RunListing:
    runs: dict[str, list[IssueRun]]  # runs de cada issue em ordem de started_at
    truncated: bool


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _selection_query(since: datetime) -> str:
    types = ", ".join(_quote(name) for name in STAGE_WORKFLOW_TYPES)
    start = _quote(since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return (
        f"WorkflowType IN ({types}) AND (StartTime >= {start} OR CloseTime >= {start}"
        f" OR ExecutionStatus = 'Running' OR {OUTCOME.name} = {_quote(OUTCOME_BLOCKED)})"
    )


def _history_query(issue_ids: Iterable[str]) -> str:
    ids = ", ".join(_quote(issue_workflow_id(kind, issue)) for issue in issue_ids for kind in _KINDS)
    return f"WorkflowId IN ({ids})"


def _to_run(execution: Any) -> IssueRun | None:
    found = stage_for_workflow(execution.id)
    if found is None:
        return None
    converted = stage_execution(execution)
    if converted is None:
        return None
    return IssueRun(found[1], execution.id, execution.run_id, converted)


async def _iterate(
    client: Any, query: str, limit: int, timeout_s: float
) -> tuple[list[IssueRun], bool]:
    """Runs de etapa da consulta, até `limit`; `True` se havia mais."""
    runs: list[IssueRun] = []
    try:
        async with asyncio.timeout(timeout_s):
            async for execution in client.list_workflows(query):
                run = _to_run(execution)
                if run is None:
                    continue
                if len(runs) >= limit:
                    return runs, True
                runs.append(run)
    except Exception as error:  # RPCError, timeout, conexão: o chamador segue sem o Temporal
        raise TemporalUnavailable(str(error)) from error
    return runs, False


def _group(runs: Iterable[IssueRun]) -> dict[str, list[IssueRun]]:
    grouped: dict[str, list[IssueRun]] = {}
    seen: set[tuple[str, str]] = set()
    for run in runs:
        if (run.workflow_id, run.run_id) in seen:
            continue
        seen.add((run.workflow_id, run.run_id))
        grouped.setdefault(run.issue_id, []).append(run)
    for items in grouped.values():
        items.sort(key=lambda run: run.execution.started_at)
    return grouped


async def _history(
    client: Any, issue_ids: list[str], cap: int, batch: int, timeout_s: float
) -> tuple[list[IssueRun], bool]:
    """Todos os runs de etapa das issues, por `WorkflowId IN (...)` em lotes de `batch` issues."""
    history: list[IssueRun] = []
    truncated = False
    for start in range(0, len(issue_ids), batch):
        remaining = cap - len(history)
        if remaining <= 0:
            return history, True
        query = _history_query(issue_ids[start : start + batch])
        runs, more = await _iterate(client, query, remaining, timeout_s)
        history.extend(runs)
        truncated = truncated or more
    return history, truncated


async def list_issue_runs(
    client: Any,
    since: datetime,
    cap: int = 5000,
    batch: int = 50,
    timeout_s: float = QUERY_TIMEOUT_S,
    extra_ids: Iterable[str] = (),
) -> RunListing:
    """Runs de etapa das issues com atividade desde `since` (ou rodando, ou na fila), mais as
    `extra_ids` (issues que o SQLite põe no período), com o histórico completo de cada uma."""
    selected, truncated = await _iterate(client, _selection_query(since), cap, timeout_s)
    issue_ids = list(dict.fromkeys([*(run.issue_id for run in selected), *extra_ids]))
    history, more = await _history(client, issue_ids, cap, batch, timeout_s)
    return RunListing(_group(history), truncated or more)


async def runs_for_issues(
    client: Any, issue_ids: Iterable[str], timeout_s: float = QUERY_TIMEOUT_S
) -> dict[str, list[IssueRun]]:
    """Todos os runs de etapa de cada issue, em ordem de início."""
    history, _ = await _history(client, list(dict.fromkeys(issue_ids)), 5000, 50, timeout_s)
    return _group(history)


async def runs_for_issue(
    client: Any, issue_id: str, timeout_s: float = QUERY_TIMEOUT_S
) -> list[IssueRun]:
    """Todos os runs de etapa de uma issue, em ordem de início."""
    return (await runs_for_issues(client, [issue_id], timeout_s)).get(issue_id, [])


async def ping(client: Any, timeout_s: float = 3.0) -> bool:
    """`True` se o Temporal responde a um `count_workflows` dentro do prazo; qualquer erro é `False`."""
    try:
        await asyncio.wait_for(client.count_workflows(), timeout_s)
    except Exception:
        return False
    return True
