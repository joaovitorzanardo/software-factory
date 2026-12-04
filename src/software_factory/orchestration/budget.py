"""Orçamento de tokens por etapa (PER-49): quando uma execução passou do limite e o texto da pergunta.

Regra pura, sem I/O: o gasto chega da activity `stage_spend` e o workflow decide com estas funções.
Cada resposta humana libera mais um bloco do mesmo tamanho (`blocks` começa em 1).
"""

from software_factory.orchestration.models import StageBudget, StageSpend
from software_factory.orchestration.token_usage import STAGE_LABELS, format_usd, provider_label


def over_budget(spend: StageSpend, budget: StageBudget, stage: str, blocks: int) -> bool:
    usd = budget.usd_for(stage)
    if usd > 0 and spend.cost_usd >= usd * blocks:
        return True
    return budget.window_share > 0 and spend.share >= budget.window_share * blocks


def _stage_label(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage)


def _percent(share: float) -> str:
    return f"{share * 100:.1f}".replace(".", ",") + "%"


def _limit_percent(share: float) -> str:
    return f"{round(share * 100)}%"


def _session_of(spend: StageSpend) -> str:
    if spend.share_provider:
        return f"da sessão do {provider_label(spend.share_provider)}"
    return "da janela de 5h"


def budget_question(
    spend: StageSpend, budget: StageBudget, stage: str, blocks: int, state: str
) -> str:
    usd = budget.usd_for(stage)
    spent: list[str] = []
    ceiling: list[str] = []
    if usd > 0:
        spent.append(f"{format_usd(spend.cost_usd)} (limite {format_usd(usd * blocks)})")
        ceiling.append(format_usd(usd * (blocks + 1)))
    if budget.window_share > 0:
        session = _session_of(spend)
        spent.append(
            f"{_percent(spend.share)} {session} "
            f"(limite {_limit_percent(budget.window_share * blocks)})"
        )
        ceiling.append(f"{_limit_percent(budget.window_share * (blocks + 1))} {session}")
    return (
        f"A etapa de {_stage_label(stage)} já gastou {' e '.join(spent)}.\n\n"
        "O limite é uma trava de custo para loops que não convergem. Responda nesta thread para "
        f"liberar mais um bloco (até {' e '.join(ceiling)}) e eu sigo com a sua resposta como "
        f"orientação. Para parar, mova a issue para fora de {state}."
    )


def budget_label(spend: StageSpend, budget: StageBudget, stage: str) -> str:
    usd = budget.usd_for(stage)
    if usd > 0:
        detail = f"{format_usd(spend.cost_usd)} de {format_usd(usd)}"
    else:
        detail = f"{_percent(spend.share)} {_session_of(spend)}"
    return f"Orçamento da etapa de {_stage_label(stage)} estourado ({detail})"
