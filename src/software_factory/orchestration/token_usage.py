"""Uso de tokens das sessões de IA: contagens, fatia da janela de uso e o comentário por issue."""

import hashlib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass

STAGE_PLAN = "plan"
STAGE_IMPLEMENT = "implement"
STAGE_REVIEW = "review"
# Ordem de exibição.
STAGE_LABELS: dict[str, str] = {
    STAGE_PLAN: "Planejamento",
    STAGE_IMPLEMENT: "Implementação",
    STAGE_REVIEW: "Review",
}
# Ordem de exibição; nome fora do dicionário aparece cru.
PROVIDER_LABELS: dict[str, str] = {"claude": "Claude Code", "codex": "Codex"}
_WORKFLOW_PREFIXES = {
    "plan-issue-": STAGE_PLAN,
    "implement-issue-": STAGE_IMPLEMENT,
    "review-issue-": STAGE_REVIEW,
}


@dataclass(frozen=True)
class TokenCounts:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def total(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_creation_tokens
            + self.cache_read_tokens
        )

    def __add__(self, other: "TokenCounts") -> "TokenCounts":
        return TokenCounts(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_creation_tokens + other.cache_creation_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
        )


@dataclass(frozen=True)
class WindowSample:
    """Primeira e última utilização vista de uma janela de 5h (identificada pelo `resets_at`)."""

    resets_at: int
    first: float
    last: float


@dataclass(frozen=True)
class SessionUsage:
    tokens: TokenCounts
    cost_usd: float | None
    model: str | None
    complete: bool  # True: veio do `result` (soma da sessão); False: estimado pelos `assistant`
    windows: tuple[WindowSample, ...]


def session_share(samples: Iterable[WindowSample]) -> float | None:
    """Fatia da janela de 5h consumida: por janela, maior `last` menos menor `first`; soma das janelas."""
    spans: dict[int, tuple[float, float]] = {}
    for sample in samples:
        low, high = spans.get(sample.resets_at, (sample.first, sample.last))
        spans[sample.resets_at] = (min(low, sample.first), max(high, sample.last))
    if not spans:
        return None
    return sum(high - low for low, high in spans.values())


def stage_for_workflow(workflow_id: str) -> tuple[str, str] | None:
    """`(etapa, issue_id)` de um id de workflow de issue; None para os demais."""
    for prefix, stage in _WORKFLOW_PREFIXES.items():
        if workflow_id.startswith(prefix):
            return stage, workflow_id[len(prefix) :]
    return None


def token_usage_comment_id(issue_id: str) -> str:
    """UUID v4 determinístico do comentário de tokens da issue (o Linear exige v4)."""
    digest = hashlib.sha256(f"token-usage:{issue_id}".encode()).digest()[:16]
    return str(uuid.UUID(bytes=digest, version=4))


@dataclass(frozen=True)
class StageUsage:
    tokens: TokenCounts
    cost_usd: float | None  # soma dos custos conhecidos; None se nenhuma sessão tem custo
    providers: tuple[str, ...]  # distintos, na ordem de PROVIDER_LABELS
    shares: tuple[tuple[str, float], ...]  # (provedor, fatia da janela de 5h de 0 a 1); só com amostras
    sessions: int
    partial: bool  # alguma sessão sem `result` (contagem estimada)


@dataclass(frozen=True)
class IssueUsage:
    stages: dict[str, StageUsage]  # só etapas com sessão, na ordem de STAGE_LABELS
    total: StageUsage | None  # None sem sessões


def _int(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def format_usd(value: float) -> str:
    return "US$ " + f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def provider_label(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider)


def order_providers(providers: Iterable[str]) -> tuple[str, ...]:
    """Distintos: os de PROVIDER_LABELS na ordem dele, depois os demais em ordem alfabética."""
    unique = set(providers)
    known = [name for name in PROVIDER_LABELS if name in unique]
    return tuple(known + sorted(unique - set(PROVIDER_LABELS)))


def _summary_line(label: str, stage: StageUsage) -> str:
    if stage.providers:
        label += f" ({', '.join(provider_label(p) for p in stage.providers)})"
    line = f"{label}: {_int(stage.tokens.total)} tokens"
    if stage.partial:
        line += " (parcial)"
    for provider, share in stage.shares:
        line += f" · {f'{share * 100:.1f}'.replace('.', ',')}% da sessão do {provider_label(provider)}"
    if stage.cost_usd is not None:
        line += f" · {format_usd(stage.cost_usd)}"
    return line


def _table_row(label: str, stage: StageUsage) -> str:
    t = stage.tokens
    cost = format_usd(stage.cost_usd) if stage.cost_usd is not None else "—"
    cells = [
        label,
        str(stage.sessions),
        _int(t.input_tokens),
        _int(t.cache_creation_tokens),
        _int(t.cache_read_tokens),
        _int(t.output_tokens),
        cost,
    ]
    return "| " + " | ".join(cells) + " |"


def render_usage_comment(usage: IssueUsage, final: bool) -> str:
    """Texto do comentário de tokens no Linear; a linha `Total` só com `final`."""
    title = "**Tokens gastos pela factory**"
    if not usage.stages:
        return f"{title}\n\nNenhuma sessão de IA registrada."
    rows = [(STAGE_LABELS[name], stage) for name, stage in usage.stages.items()]
    if final and usage.total is not None:
        rows.append(("Total", usage.total))
    header = [
        "| Etapa | Sessões | Input | Cache (escrita) | Cache (leitura) | Output | Custo |",
        "|---|---|---|---|---|---|---|",
    ]
    lines = [title, ""]
    lines += [_summary_line(label, stage) for label, stage in rows]
    lines += ["", "+++ Detalhes", ""] + header
    lines += [_table_row(label, stage) for label, stage in rows]
    lines += ["", "+++"]
    return "\n".join(lines)
