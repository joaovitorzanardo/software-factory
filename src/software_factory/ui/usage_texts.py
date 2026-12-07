"""Textos da tela Usage montados por regra (PER-70): "What drove the cost" de cada issue, o resumo
do período e as notas dos painéis.

Regras determinísticas sobre as sessões já carregadas, sem chamada de IA. Textos em inglês, como o
resto da UI. `usage` não importa este módulo (evita ciclo).
"""

from collections.abc import Iterable

from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.orchestration.sessions import MAX_FIX_ATTEMPTS
from software_factory.ui.reads import IssueRow
from software_factory.ui.usage import (
    _group,
    _stage_order,
    by_project,
    cost_stats,
    issue_costs,
    sum_cost,
)
from software_factory.ui.usage_reads import UsageSession

STAGE_NAMES = {"plan": "Planning", "implement": "Implementation", "review": "Review"}
MAX_DRIVERS = 2
OUTLIER_MULTIPLE = 2.0
DOMINANT_STAGE_SHARE = 0.6
LOW_CACHE_SHARE = 0.5
CACHE_NOTE_SHARE = 0.5
NEARLY_AS_MUCH = 0.75
STRAIGHT_PATH = "Straight path: no fix attempts, questions or extra review rounds"
FIX_LOOP_ACTIVITIES = ("analyze_failure", "implement_fix")
FIX_LOOP_KINDS = ("analyze", "fix")
FIRST_PASS_ACTIVITY = "implement_plan"
FIRST_PASS_KIND = "implement"
CACHE_NOTE = (
    "Cache reads are most of the tokens but the cheapest kind, so stages are ranked by cost,"
    " not by token volume."
)
# Motivos de pergunta com driver próprio; os demais (inclusive `None`) contam como pergunta comum.
_SPECIAL_REASONS = ("sensitive_merge", "merge_conflict", "fix_limit")


def money(value: float) -> str:
    return f"${value:,.2f}"


def percent(share: float) -> str:
    return f"{share * 100:.0f}%"


def stage_name(stage: str) -> str:
    return STAGE_NAMES.get(stage, stage)


def _plural(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n} {singular if n == 1 else plural or singular + 's'}"


def _is(session: UsageSession, activities: Iterable[str], kinds: Iterable[str]) -> bool:
    """Pela `activity`; sessão com só o `session_kind` (ou vice-versa) também conta."""
    return session.activity in activities or session.kind in kinds


def is_fix_loop(session: UsageSession) -> bool:
    return _is(session, FIX_LOOP_ACTIVITIES, FIX_LOOP_KINDS)


def _count(sessions: list[UsageSession], activity: str, kind: str) -> int:
    return sum(1 for s in sessions if _is(s, (activity,), (kind,)))


def _stage_costs(sessions: list[UsageSession]) -> dict[str, float | None]:
    by_stage = _group(sessions, lambda s: s.stage)
    return {stage: sum_cost(by_stage[stage])[1] for stage in _stage_order(by_stage)}


def _dominant_stage(sessions: list[UsageSession]) -> str | None:
    """Só etapas com custo conhecido contam: etapa só com sessões Codex (custo `None`) não vale
    como segunda etapa."""
    total = sum_cost(sessions)[1]
    costs = {stage: cost for stage, cost in _stage_costs(sessions).items() if cost is not None}
    if not total or len(costs) < 2:
        return None
    stage, cost = max(costs.items(), key=lambda item: item[1])
    share = cost / total
    if share < DOMINANT_STAGE_SHARE:
        return None
    return f"{stage_name(stage)} took {percent(share)} of the cost"


def _low_cache(sessions: list[UsageSession]) -> str | None:
    tokens = sum_cost(sessions)[0]
    read = tokens.cache_read_tokens
    total_input = tokens.input_tokens + tokens.cache_creation_tokens + read
    if total_input <= 0 or read / total_input >= LOW_CACHE_SHARE:
        return None
    return f"Low cache reuse ({percent(read / total_input)} of input read from cache)"


def drivers(sessions: list[UsageSession], rounds: int, reasons: list[str | None]) -> list[str]:
    """O que pesou no custo da issue, em ordem de prioridade, cortado em `MAX_DRIVERS`."""
    found: list[str] = []
    fixes = _count(sessions, "implement_fix", "fix")
    if fixes:
        found.append(_plural(fixes, "red-test fix attempt"))
    if rounds >= MAX_REVIEW_ROUNDS:
        found.append(f"Review hit the {MAX_REVIEW_ROUNDS}-round limit")
    elif rounds >= 2:
        found.append(f"{rounds} review rounds")
    review_fixes = _count(sessions, "implement_review_fix", "review_fix")
    if review_fixes:
        found.append(_plural(review_fixes, "review fix", "review fixes"))
    if "sensitive_merge" in reasons:
        found.append("Sensitive file change needed confirmation before merge")
    if _count(sessions, "resolve_conflicts", "resolve_conflicts"):
        found.append("Merge conflict resolved in a dedicated session")
    elif "merge_conflict" in reasons:
        found.append("Merge conflict needed a human answer")
    if "fix_limit" in reasons:
        found.append(f"Hit the {MAX_FIX_ATTEMPTS}-attempt fix limit and asked for help")
    common = sum(1 for reason in reasons if reason not in _SPECIAL_REASONS)
    if common:
        found.append(f"{_plural(common, 'question')} waited on a human answer")
    if not found:
        found.append(STRAIGHT_PATH)
    for text in (_dominant_stage(sessions), _low_cache(sessions)):
        if text:
            found.append(text)
    return found[:MAX_DRIVERS]


def with_drivers(
    rows: list[dict], sessions: list[UsageSession], reasons: dict[str, list[str | None]]
) -> list[dict]:
    """Cópias das linhas de `usage.issue_rows` com `drivers`."""
    by_issue = _group(sessions, lambda s: s.issue_id)
    return [
        {
            **row,
            "drivers": drivers(
                by_issue.get(row["issue_id"], []), row["rounds"], reasons.get(row["issue_id"], [])
            ),
        }
        for row in rows
    ]


def _cost_of(sessions: Iterable[UsageSession]) -> float:
    return sum_cost(sessions)[1] or 0


def _fix_loop(sessions: list[UsageSession]) -> list[UsageSession]:
    return [s for s in sessions if is_fix_loop(s)]


def _top_stage(sessions: list[UsageSession], total: float) -> str:
    stage, cost = max(_stage_costs(sessions).items(), key=lambda item: item[1] or 0)
    text = f"{stage_name(stage)} takes {percent((cost or 0) / total)} of the estimated cost"
    loop = _cost_of(_fix_loop(sessions))
    if loop > 0:
        text += f", and the red-test fix loop alone {money(loop)} ({percent(loop / total)})"
    return text + "."


def _top_project(sessions: list[UsageSession], issues: dict[str, IssueRow]) -> str | None:
    known = [
        item
        for item in by_project(sessions, issues)
        if item["project"] is not None and item["cost"]["cost_usd"] is not None
    ]
    if len(known) < 2:
        return None
    top = known[0]
    name = top["project"]["name"] or top["project"]["id"]
    return f"{name} is the most expensive project at {percent(top['share'])}."


def _outlier(sessions: list[UsageSession], issues: dict[str, IssueRow]) -> str | None:
    median = cost_stats(sessions)["median_usd"]
    known = {i: cost for i, cost in issue_costs(sessions).items() if cost is not None}
    if not median or not known:
        return None
    issue_id, cost = max(known.items(), key=lambda item: item[1])
    if cost < OUTLIER_MULTIPLE * median:
        return None
    issue = issues.get(issue_id)
    identifier = issue.identifier if issue and issue.identifier else issue_id
    return f"{identifier} cost {money(cost)}, {cost / median:.1f}× the median issue."


def summary(sessions: list[UsageSession], issues: dict[str, IssueRow]) -> str | None:
    """Resumo do período: etapa mais cara (com o fix loop), projeto mais caro e issue fora da
    curva. `None` sem sessões ou sem custo conhecido."""
    total = sum_cost(sessions)[1]
    if not total:
        return None
    parts = [
        _top_stage(sessions, total),
        _top_project(sessions, issues),
        _outlier(sessions, issues),
    ]
    return " ".join(part for part in parts if part)


def _by_kind_note(sessions: list[UsageSession]) -> str | None:
    loop = _fix_loop(sessions)
    loop_cost = _cost_of(loop)
    if loop_cost <= 0:
        return None
    text = (
        "Fix loop (analyze_failure + implement_fix) costs"
        f" {money(loop_cost)} across {_plural(len(loop), 'session')}"
    )
    first = _cost_of(s for s in sessions if _is(s, (FIRST_PASS_ACTIVITY,), (FIRST_PASS_KIND,)))
    if first <= 0:
        return text + "."
    ratio = loop_cost / first
    if ratio >= 1:
        comparison = "more than the first implementation pass"
    elif ratio >= NEARLY_AS_MUCH:
        comparison = "nearly as much as the first implementation pass"
    else:
        comparison = f"{percent(ratio)} of the first implementation pass"
    return f"{text}, {comparison}."


def _token_mix_note(sessions: list[UsageSession]) -> str | None:
    tokens = sum_cost(sessions)[0]
    if tokens.total <= 0 or tokens.cache_read_tokens / tokens.total < CACHE_NOTE_SHARE:
        return None
    return CACHE_NOTE


def notes(sessions: list[UsageSession]) -> dict[str, str | None]:
    """Notas dos painéis "Where in the pipeline" (`by_kind`) e "Token mix by stage"
    (`token_mix`)."""
    return {"by_kind": _by_kind_note(sessions), "token_mix": _token_mix_note(sessions)}
