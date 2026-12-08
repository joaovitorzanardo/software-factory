"""Montagem pura das telas Projects e Project detail da API da UI (PER-29, parte 2). Sem I/O.

As regras de negócio estão em `docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-parte-2-design.md`.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from statistics import median

from software_factory.orchestration.issue_view import (
    STATE_FAILED,
    STATE_QUEUED,
    STATE_RUNNING,
    STATE_WAITING,
)
from software_factory.orchestration.token_usage import STAGE_LABELS, TokenCounts
from software_factory.ui.assemble import IssueItem, iso, row_json, select, stages_json
from software_factory.ui.projects_reads import ProjectRow, SessionCost
from software_factory.ui.reads import parse_iso, tokens_json

SERIES_DAYS = 7
RECENT_LIMIT = 10
_RUNNING_STATES = (STATE_RUNNING, STATE_WAITING)


def _known_sum(values: Iterable[float | None]) -> float | None:
    """Soma só dos valores conhecidos; `None` quando nenhum é."""
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def _state(item: IssueItem) -> str | None:
    return item.view.state if item.view is not None else None


def cost_series(
    costs: list[SessionCost], project_of: dict[str, str], now: datetime
) -> dict[str, list[dict]]:
    """Custo diário (UTC) de hoje−6 até hoje, por projeto de `project_of` (`issue_id → project_id`).
    Dia sem sessão = `0.0`; dia só com sessões sem custo = `None`."""
    today = now.astimezone(UTC).date()
    days = [today - timedelta(days=offset) for offset in range(SERIES_DAYS - 1, -1, -1)]
    buckets: dict[str, dict] = {
        project_id: {day: [] for day in days} for project_id in set(project_of.values())
    }
    for entry in costs:
        project_id = project_of.get(entry.issue_id)
        day = entry.recorded_at.astimezone(UTC).date()
        if project_id is not None and day in buckets[project_id]:
            buckets[project_id][day].append(entry.cost_usd)
    return {
        project_id: [
            {"date": day.isoformat(), "cost_usd": _known_sum(values) if values else 0.0}
            for day, values in by_day.items()
        ]
        for project_id, by_day in buckets.items()
    }


def _empty_series(now: datetime) -> list[dict]:
    today = now.astimezone(UTC).date()
    return [
        {"date": (today - timedelta(days=offset)).isoformat(), "cost_usd": 0.0}
        for offset in range(SERIES_DAYS - 1, -1, -1)
    ]


def _matches_type(item: IssueItem, type_: str | None) -> bool:
    return type_ is None or (item.issue.type or "").casefold() == type_.casefold()


def _failure_rate(items: list[IssueItem]) -> float | None:
    if not items:
        return None
    return sum(1 for item in items if _state(item) == STATE_FAILED) / len(items)


def _trend(current: float | None, previous: float | None) -> str | None:
    if current is None or previous is None:
        return None
    if current > previous:
        return "up"
    if current < previous:
        return "down"
    return "flat"


def _last_activity(items: list[IssueItem]) -> dict | None:
    dated = [item for item in items if item.updated_at is not None]
    if not dated:
        return None
    latest = max(dated, key=lambda item: item.updated_at)
    return {
        "identifier": latest.issue.identifier,
        "title": latest.issue.title,
        "state": _state(latest),
        "at": iso(latest.updated_at),
    }


def project_cards(
    projects: dict[str, ProjectRow],
    items: list[IssueItem],
    costs: list[SessionCost],
    merges: dict[str, datetime],
    *,
    start: datetime,
    end: datetime,
    now: datetime,
    states: frozenset[str] | None,
    type_: str | None,
    q: str | None,
    temporal_available: bool,
) -> list[dict]:
    """Um card por projeto (filtrado por `q` e `states`), do maior uso de tokens no período para o
    menor; empate pelo nome. `type_` restringe todas as contas do card."""
    previous_start = start - (end - start)
    by_project: dict[str, list[IssueItem]] = {project_id: [] for project_id in projects}
    for entry in items:
        project_id = entry.issue.project_id
        if project_id in by_project and _matches_type(entry, type_):
            by_project[project_id].append(entry)
    project_of = {
        entry.issue_id: project_id
        for project_id, entries in by_project.items()
        for entry in entries
    }
    series = cost_series(costs, project_of, now)
    # `cost_7d_usd` soma os mesmos dias da série, mas sobre as sessões: só sessões sem custo
    # dão `None` (na série, dia sem sessão já vira 0.0).
    today = now.astimezone(UTC).date()
    series_start = today - timedelta(days=SERIES_DAYS - 1)
    week_costs: dict[str, list[float | None]] = {project_id: [] for project_id in projects}
    for entry in costs:
        project_id = project_of.get(entry.issue_id)
        if project_id is not None and series_start <= entry.recorded_at.astimezone(UTC).date() <= today:
            week_costs[project_id].append(entry.cost_usd)
    period_costs: dict[str, list[SessionCost]] = {project_id: [] for project_id in projects}
    for entry in costs:
        project_id = project_of.get(entry.issue_id)
        if project_id is not None and start <= entry.recorded_at <= end:
            period_costs[project_id].append(entry)

    cards: list[dict] = []
    needle = (q or "").casefold()
    for project_id, project in projects.items():
        if needle and needle not in project.name.casefold():
            continue
        entries = by_project[project_id]
        if states is not None and not any(_state(entry) in states for entry in entries):
            continue
        current = select(entries, start, end, None, None)
        previous = [
            entry
            for entry in entries
            if entry.updated_at is not None and previous_start <= entry.updated_at < start
        ]
        tokens = sum((entry.tokens for entry in period_costs[project_id]), TokenCounts())
        failures = None
        if temporal_available:
            rate, previous_rate = _failure_rate(current), _failure_rate(previous)
            failures = {
                "count": sum(1 for entry in current if _state(entry) == STATE_FAILED),
                "rate": rate,
                "previous_rate": previous_rate,
                "trend": _trend(rate, previous_rate),
            }
        cards.append(
            {
                "id": project.project_id,
                "name": project.name,
                "prefix": project.prefix,
                "description": project.description,
                "url": project.url,
                "repo": project.repo,
                "tokens": tokens_json(
                    tokens, _known_sum(entry.cost_usd for entry in period_costs[project_id])
                ),
                "cost_series": series.get(project_id) or _empty_series(now),
                "cost_7d_usd": _known_sum(week_costs[project_id])
                if week_costs[project_id] else 0.0,
                "executions": {
                    "total": len(current),
                    "completed": sum(1 for entry in current if entry.issue_id in merges),
                },
                "failures": failures,
                "running": sum(1 for e in entries if _state(e) in _RUNNING_STATES)
                if temporal_available else None,
                "queued": sum(1 for e in entries if _state(e) == STATE_QUEUED)
                if temporal_available else None,
                "needs_you": any(entry.question is not None for entry in entries),
                "last_activity": _last_activity(entries),
            }
        )  # fmt: skip
    cards.sort(key=lambda card: (-card["tokens"]["total"], card["name"]))
    return cards


def _median(values: Iterable[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return median(known) if known else None


def _begin(item: IssueItem) -> datetime | None:
    """Início da issue: `issues.started_at` ou, sem ele, o primeiro run do visibility."""
    started = parse_iso(item.issue.started_at)
    if started is not None:
        return started
    starts = [run.execution.started_at for run in item.runs]
    return min(starts) if starts else None


def _cycle_s(item: IssueItem, merged_at: datetime) -> float | None:
    begin = _begin(item)
    return (merged_at - begin).total_seconds() if begin is not None else None


def _first_pass(items: list[IssueItem], first_tests: dict[str, str]) -> float | None:
    tested = [item for item in items if item.issue_id in first_tests]
    if not tested:
        return None
    return sum(1 for item in tested if first_tests[item.issue_id] == "passed") / len(tested)


def _total_cost(item: IssueItem) -> float | None:
    total = item.usage.usage.total if item.usage else None
    return total.cost_usd if total else None


def _stage_cost(item: IssueItem, stage: str) -> float | None:
    usage = item.usage.usage.stages.get(stage) if item.usage else None
    return usage.cost_usd if usage else None


def _cost_per_merged(items: list[IssueItem]) -> float | None:
    known = [cost for cost in (_total_cost(item) for item in items) if cost is not None]
    return sum(known) / len(known) if known else None


def _stage_time_s(item: IssueItem, stage: str, now: datetime) -> float | None:
    """Soma das durações dos runs da etapa (run aberto conta até `now`); `None` sem run."""
    runs = [run.execution for run in item.runs if run.execution.stage == stage]
    if not runs:
        return None
    return sum(
        ((run.closed_at or now) - run.started_at).total_seconds() for run in runs
    )


def _where_time_and_money_go(items: list[IssueItem], now: datetime) -> list[dict]:
    costs = {
        stage: [_stage_cost(item, stage) for item in items] for stage in STAGE_LABELS
    }
    totals = {stage: _known_sum(values) for stage, values in costs.items()}
    overall = _known_sum(totals.values())
    return [
        {
            "stage": stage,
            "time_median_s": _median(_stage_time_s(item, stage, now) for item in items),
            "cost_median_usd": _median(costs[stage]),
            "cost_share": (totals[stage] or 0.0) / overall if overall else None,
        }
        for stage in STAGE_LABELS
    ]


def _github_url(repo: str | None) -> str | None:
    return f"https://github.com/{repo}" if repo else None


def project_detail(
    project: ProjectRow,
    items: list[IssueItem],
    merges: dict[str, datetime],
    first_tests: dict[str, str],
    answers: dict[str, list[datetime]],
    *,
    start: datetime,
    end: datetime,
    now: datetime,
    temporal_available: bool,
) -> dict:
    """Detalhe do projeto (sem o `up_next`, que a rota acrescenta). `items` são só os do projeto.
    Sem item, só o cabeçalho vem preenchido; `header.running` é `None` com o Temporal fora."""
    starts = [parse_iso(item.issue.started_at) for item in items]
    starts = [value for value in starts if value is not None]
    result = {
        "header": {
            "id": project.project_id,
            "name": project.name,
            "prefix": project.prefix,
            "url": project.url,
            "repo": project.repo,
            "default_branch": project.default_branch,
            "done": {
                "merged": sum(1 for item in items if item.issue_id in merges),
                "since": iso(min(starts)) if starts else None,
            },
            "running": sum(1 for item in items if _state(item) in _RUNNING_STATES)
            if temporal_available else None,
            "repo_url": _github_url(project.repo),
        },
        "empty": not items,
        "performance": None,
        "where_time_and_money_go": None,
        "about": None,
        "recent": None,
    }
    if not items:
        return result

    previous_start = start - (end - start)

    def merged_in(low: datetime, high: datetime, inclusive: bool) -> list[IssueItem]:
        return [
            item
            for item in items
            if item.issue_id in merges
            and low <= merges[item.issue_id]
            and (merges[item.issue_id] <= high if inclusive else merges[item.issue_id] < high)
        ]

    def answered_in(low: datetime, high: datetime, inclusive: bool) -> int:
        return sum(
            1
            for item in items
            for when in answers.get(item.issue_id, ())
            if low <= when and (when <= high if inclusive else when < high)
        )

    current = merged_in(start, end, True)
    previous = merged_in(previous_start, start, False)

    def pair(compute) -> dict:
        return {"current": compute(current), "previous": compute(previous)}

    result["performance"] = {
        "merged": pair(len),
        "cycle_time_median_s": pair(
            lambda chosen: _median(_cycle_s(item, merges[item.issue_id]) for item in chosen)
        ),
        "first_pass_green": pair(lambda chosen: _first_pass(chosen, first_tests)),
        "human_interventions": {
            "current": answered_in(start, end, True),
            "previous": answered_in(previous_start, start, False),
        },
        "cost_per_merged_usd": pair(_cost_per_merged),
    }
    result["where_time_and_money_go"] = _where_time_and_money_go(current, now)
    result["about"] = {
        "description": project.description,
        "links": {"linear": project.url, "repo": _github_url(project.repo)},
        "test_command": project.test_command,
        "labels": list(project.trigger_labels),
    }
    far = datetime.min.replace(tzinfo=UTC)
    recent = sorted(items, key=lambda item: item.updated_at or far, reverse=True)
    result["recent"] = [
        {**row_json(item, now), "stages": stages_json(item.usage)} for item in recent[:RECENT_LIMIT]
    ]
    return result
