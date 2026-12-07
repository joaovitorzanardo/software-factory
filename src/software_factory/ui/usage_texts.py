"""Textos da tela Usage montados por regra (PER-70): "What drove the cost" de cada issue, o resumo
do período e as notas dos painéis.

Regras determinísticas sobre as sessões já carregadas, sem chamada de IA. Textos em inglês, como o
resto da UI. `usage` não importa este módulo (evita ciclo).
"""

from collections.abc import Iterable

from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.orchestration.sessions import MAX_FIX_ATTEMPTS
from software_factory.ui.usage import _group, _stage_order, sum_cost
from software_factory.ui.usage_reads import UsageSession

STAGE_NAMES = {"plan": "Planning", "implement": "Implementation", "review": "Review"}
MAX_DRIVERS = 2
OUTLIER_MULTIPLE = 2.0
DOMINANT_STAGE_SHARE = 0.6
LOW_CACHE_SHARE = 0.5
STRAIGHT_PATH = "Straight path: no fix attempts, questions or extra review rounds"
FIX_LOOP_ACTIVITIES = ("analyze_failure", "implement_fix")
FIX_LOOP_KINDS = ("analyze", "fix")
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
    total = sum_cost(sessions)[1]
    costs = _stage_costs(sessions)
    if not total or len(costs) < 2:
        return None
    stage, cost = max(costs.items(), key=lambda item: item[1] or 0)
    share = (cost or 0) / total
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
