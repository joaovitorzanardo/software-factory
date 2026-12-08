"""Montagem pura da tela Usage (PER-29, parte 3): filtros, cards, cortes e a tabela de issues.

Custo = soma dos custos conhecidos; nenhum conhecido = `None`, nunca 0. Sessões Codex sem custo
contam nos tokens e nas sessões, mas não no custo.
"""

import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from software_factory.orchestration.token_usage import STAGE_LABELS, STAGE_REVIEW, TokenCounts
from software_factory.ui.assemble import parse_period
from software_factory.ui.reads import FIX_ACTIVITIES, IssueRow, tokens_json
from software_factory.ui.usage_reads import UsageSession

PERIODS = ("today", "week", "14d", "30d", "range")
DEFAULT_PERIOD = "30d"
UNKNOWN_KIND = "unknown"
OUTLIER_MULTIPLE = 2.0  # custo da issue ≥ 2× a mediana do período = fora da curva
LENS_GROUP = "lens"
LEGACY_KINDS = {  # `activity` de antes da PER-45 → `session_kind` equivalente
    "implement_plan": "implement",
    "analyze_failure": "analyze",
    "implement_fix": "fix",
    "implement_review_fix": "review_fix",
}
KIND_LABELS = {
    "plan": "Planning", "implement": "Implementation", "analyze": "Failure analysis",
    "fix": "Fix", "lens": "Review lenses", "lens_correctness": "Correctness lens",
    "lens_security": "Security lens", "triage": "Triage", "review_fix": "Review fix",
    "resolve_conflicts": "Conflict resolution", "unknown": "Unknown",
}  # fmt: skip


def kind_label(kind: str) -> str:
    """Rótulo do tipo de sessão; desconhecido vira o próprio nome legível."""
    return KIND_LABELS.get(kind) or kind.replace("_", " ").capitalize()


def resolve_period(
    period: str, from_: str | None, to: str | None, now: datetime
) -> tuple[datetime, datetime]:
    """Início e fim do período; `30d` aqui, os demais pelo `assemble.parse_period`."""
    if period == "30d":
        return now - timedelta(days=30), now
    if period not in PERIODS:
        raise ValueError(f"period deve ser um de {', '.join(PERIODS)}")
    return parse_period(period, from_, to, now)


@dataclass(frozen=True)
class UsageFilter:
    project: str | None = None
    type: str | None = None
    epic: str | None = None

    @property
    def active(self) -> bool:
        return bool(self.project or self.type or self.epic)


def _same(value: str | None, wanted: str) -> bool:
    return value is not None and value.casefold() == wanted.casefold()


def issue_matches(issue: IssueRow | None, f: UsageFilter) -> bool:
    """Sem filtro, tudo passa; com filtro, issue sem linha em `issues` (sem backfill) sai."""
    if not f.active:
        return True
    if issue is None or issue.title is None:
        return False
    if f.project and issue.project_id != f.project:
        return False
    if f.type and not _same(issue.type, f.type):
        return False
    if f.epic and not _same(issue.epic_identifier, f.epic):
        return False
    return True


def apply_filter(
    sessions: list[UsageSession], issues: dict[str, IssueRow], f: UsageFilter
) -> list[UsageSession]:
    if not f.active:
        return list(sessions)
    return [s for s in sessions if issue_matches(issues.get(s.issue_id), f)]


def session_kind(session: UsageSession) -> str:
    """`session_kind`; antes da PER-45, a `activity`; sem ela, `unknown`."""
    return session.kind or session.activity or UNKNOWN_KIND


def sum_cost(sessions: Iterable[UsageSession]) -> tuple[TokenCounts, float | None]:
    tokens = TokenCounts()
    costs: list[float] = []
    for session in sessions:
        tokens = tokens + session.tokens
        if session.cost_usd is not None:
            costs.append(session.cost_usd)
    return tokens, (sum(costs) if costs else None)


def _cost_json(sessions: Iterable[UsageSession]) -> dict:
    return tokens_json(*sum_cost(sessions))


def _group(sessions: Iterable[UsageSession], key) -> dict:
    groups: dict = {}
    for session in sessions:
        groups.setdefault(key(session), []).append(session)
    return groups


def _stage_order(stages: Iterable[str]) -> list[str]:
    present = set(stages)
    known = [stage for stage in STAGE_LABELS if stage in present]
    return known + sorted(present - set(STAGE_LABELS))


def _stages(sessions: list[UsageSession]) -> dict[str, dict]:
    by_stage = _group(sessions, lambda s: s.stage)
    return {stage: _cost_json(by_stage[stage]) for stage in _stage_order(by_stage)}


def issue_costs(sessions: Iterable[UsageSession]) -> dict[str, float | None]:
    """Custo no período por issue."""
    return {
        issue_id: sum_cost(items)[1]
        for issue_id, items in _group(sessions, lambda s: s.issue_id).items()
    }


def cost_stats(sessions: Iterable[UsageSession]) -> dict:
    """Mediana e média do custo no período sobre as issues com custo conhecido."""
    known = [cost for cost in issue_costs(sessions).values() if cost is not None]
    if not known:
        return {"median_usd": None, "mean_usd": None, "issues": 0}
    return {
        "median_usd": statistics.median(known),
        "mean_usd": statistics.mean(known),
        "issues": len(known),
    }


def cards(
    sessions: list[UsageSession],
    issues: dict[str, IssueRow],
    f: UsageFilter,
    merged: set[str],
    totals: dict[str, float | None],
    window: dict | None,
) -> dict:
    """Os cards. O custo por issue mergeada usa o custo total da issue (`totals`), não só o do
    período: o merge fecha a issue inteira."""
    merged_ids = [i for i in merged if issue_matches(issues.get(i), f)]
    known = [totals[i] for i in merged_ids if totals.get(i) is not None]
    per_merged = sum(known) / len(merged_ids) if merged_ids and known else None
    return {
        "cost": _cost_json(sessions),
        "cost_per_merged_issue": {"cost_usd": per_merged, "merged": len(merged_ids)},
        "cost_per_issue": cost_stats(sessions),
        "window": window,
    }


def _project(issue: IssueRow | None) -> dict | None:
    if issue is None or issue.project_id is None:
        return None
    return {"id": issue.project_id, "name": issue.project_name}


def _share(part: float | None, total: float | None) -> float | None:
    if part is None or not total:
        return None
    return part / total


def by_project(sessions: list[UsageSession], issues: dict[str, IssueRow]) -> list[dict]:
    """Custo por projeto × etapa; custo maior primeiro, depois o nome; sem projeto no fim do
    empate."""
    total = sum_cost(sessions)[1]
    groups = _group(sessions, lambda s: (_project(issues.get(s.issue_id)) or {}).get("id"))
    items = []
    for items_of in groups.values():
        cost = _cost_json(items_of)
        items.append(
            {
                "project": _project(issues.get(items_of[0].issue_id)),
                "issues": len({s.issue_id for s in items_of}),
                "cost": cost,
                "share": _share(cost["cost_usd"], total),
                "stages": _stages(items_of),
            }
        )

    def order(item: dict) -> tuple:
        project = item["project"]
        name = (project or {}).get("name") or ""
        return (-(item["cost"]["cost_usd"] or 0), project is None, name)

    return sorted(items, key=order)


def _normalized_kind(session: UsageSession) -> str:
    kind = session_kind(session)
    return LEGACY_KINDS.get(kind, kind)


def _kind_json(kind: str, group: list[UsageSession]) -> dict:
    return {"kind": kind, "label": kind_label(kind), "sessions": len(group), "cost": _cost_json(group)}


def _kind_order(item: dict) -> tuple:
    return (-(item["cost"]["cost_usd"] or 0), item["kind"])


def by_kind(sessions: list[UsageSession]) -> list[dict]:
    """Custo por tipo de sessão, agrupado por etapa (ordem de `STAGE_LABELS`). Kinds legados são
    normalizados (`LEGACY_KINDS`) e as lentes (`lens_*`) viram um grupo `lens` com `members`."""
    by_stage = _group(sessions, lambda s: s.stage)
    result = []
    for stage in _stage_order(by_stage):
        items = by_stage[stage]
        groups = _group(
            items,
            lambda s: LENS_GROUP if _normalized_kind(s).startswith("lens_") else _normalized_kind(s),
        )
        kinds = []
        for kind, group in groups.items():
            members: list[dict] = []
            if kind == LENS_GROUP:
                members = [
                    _kind_json(member, of)
                    for member, of in _group(group, _normalized_kind).items()
                ]
                members.sort(key=_kind_order)
            kinds.append({**_kind_json(kind, group), "members": members})
        kinds.sort(key=_kind_order)
        result.append(
            {"stage": stage, "cost": _cost_json(items), "sessions": len(items), "kinds": kinds}
        )
    return result


def token_mix(sessions: list[UsageSession]) -> list[dict]:
    """Tokens por etapa, com o custo médio por sessão (`None` sem custo conhecido)."""
    by_stage = _group(sessions, lambda s: s.stage)
    result = []
    for stage in _stage_order(by_stage):
        items = by_stage[stage]
        tokens, cost = sum_cost(items)
        result.append(
            {
                "stage": stage,
                "tokens": tokens_json(tokens, cost),
                "sessions": len(items),
                "cost_per_session_usd": cost / len(items) if cost is not None else None,
            }
        )
    return result


def options(sessions: list[UsageSession], issues: dict[str, IssueRow]) -> dict:
    """Opções dos filtros, a partir das issues das sessões (sem os filtros aplicados)."""
    projects: dict[str, str | None] = {}
    types: set[str] = set()
    epics: dict[str, str | None] = {}
    for issue_id in {s.issue_id for s in sessions}:
        issue = issues.get(issue_id)
        if issue is None:
            continue
        if issue.project_id:
            projects[issue.project_id] = issue.project_name
        if issue.type:
            types.add(issue.type)
        if issue.epic_identifier:
            epics[issue.epic_identifier] = issue.epic_title
    return {
        "projects": [
            {"id": pid, "name": name}
            for pid, name in sorted(projects.items(), key=lambda p: (p[1] or "", p[0]))
        ],
        "types": sorted(types),
        "epics": [
            {"identifier": ident, "title": title} for ident, title in sorted(epics.items())
        ],
    }


def issue_rows(
    sessions: list[UsageSession],
    issues: dict[str, IssueRow],
    rounds: dict[str, int] | None,
    questions: dict[str, int],
) -> list[dict]:
    """A tabela "Issues por custo": custo no período maior primeiro (`None` no fim), depois o
    `identifier`. Sem `review_rounds` (`rounds is None`), rodadas = maior `round` das sessões de
    review da issue."""
    median = cost_stats(sessions)["median_usd"]
    rows = []
    for issue_id, items in _group(sessions, lambda s: s.issue_id).items():
        issue = issues.get(issue_id)
        cost = _cost_json(items)
        if rounds is None:
            review = [s.round for s in items if s.stage == STAGE_REVIEW and s.round is not None]
            issue_rounds = max(review, default=0)
        else:
            issue_rounds = rounds.get(issue_id, 0)
        multiple = (
            round(cost["cost_usd"] / median, 2) if cost["cost_usd"] is not None and median else None
        )
        rows.append(
            {
                "identifier": issue.identifier if issue else issue_id,
                "issue_id": issue_id,
                "title": issue.title if issue else None,
                "url": issue.url if issue else None,
                "project": _project(issue),
                "type": issue.type if issue else None,
                "cost": cost,
                "stages": _stages(items),
                "sessions": len(items),
                "rounds": issue_rounds,
                "fixes": sum(1 for s in items if s.activity in FIX_ACTIVITIES),
                "questions": questions.get(issue_id, 0),
                "median_multiple": multiple,
                "outlier": bool(
                    cost["cost_usd"] is not None
                    and median
                    and cost["cost_usd"] >= OUTLIER_MULTIPLE * median
                ),
            }
        )
    def order(row: dict) -> tuple:
        cost = row["cost"]["cost_usd"]
        return (cost is None, -(cost or 0), row["identifier"])

    rows.sort(key=order)
    return rows
