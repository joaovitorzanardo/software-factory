"""Relatório JSON das lentes da review e regras mecânicas da triagem (módulo puro, sem I/O)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import (
    REVIEW_SEVERITIES,
    ReviewFinding,
    ReviewReport,
    ReviewRound,
    finding_key,
)

FINDING_DETAIL_CAP = 1000

_LENS_FINDING_FIELDS = ("severity", "file", "line", "title", "detail", "evidence")


@dataclass(frozen=True)
class LensFinding:
    lens: str
    severity: str
    file: str
    line: int | None
    title: str
    detail: str
    evidence: str


@dataclass(frozen=True)
class LensReport:
    lens: str
    summary: str
    findings: tuple[LensFinding, ...]


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str


def invalid(source: str, message: str) -> ApplicationError:
    return ApplicationError(f"{source} inválido: {message}", non_retryable=True)


def _parse_lens_finding(source: str, lens: str, index: int, raw: Any) -> LensFinding:
    if not isinstance(raw, dict):
        raise invalid(source, f"achado {index} não é objeto")
    missing = [name for name in _LENS_FINDING_FIELDS if name not in raw]
    if missing:
        raise invalid(source, f"achado {index} sem {', '.join(missing)}")
    for name in ("file", "title", "detail", "evidence"):
        if not isinstance(raw[name], str):
            raise invalid(source, f"achado {index}: {name} não é texto")
    if raw["severity"] not in REVIEW_SEVERITIES:
        raise invalid(
            source, f"achado {index}: severity {raw['severity']!r} fora de {REVIEW_SEVERITIES}"
        )
    line = raw["line"]
    if line is not None and (isinstance(line, bool) or not isinstance(line, int)):
        raise invalid(source, f"achado {index}: line {line!r} não é inteiro nem null")
    if not raw["evidence"].strip():
        raise invalid(source, f"achado {index}: evidence vazia")
    return LensFinding(
        lens=lens,
        severity=raw["severity"],
        file=raw["file"],
        line=line,
        title=raw["title"],
        detail=raw["detail"][:FINDING_DETAIL_CAP],
        evidence=raw["evidence"][:FINDING_DETAIL_CAP],
    )


def parse_lens_report(text: str, lens: str) -> LensReport:
    """Valida o JSON de uma lente; qualquer desvio do schema falha sem retry."""
    source = f"{lens}.json"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise invalid(source, f"JSON malformado ({error})") from None
    if not isinstance(data, dict):
        raise invalid(source, "raiz não é objeto")
    summary = data.get("summary")
    findings = data.get("findings")
    if not isinstance(summary, str):
        raise invalid(source, "summary ausente ou não é texto")
    if not isinstance(findings, list):
        raise invalid(source, "findings ausente ou não é lista")
    return LensReport(
        lens=lens,
        summary=summary,
        findings=tuple(
            _parse_lens_finding(source, lens, i, raw) for i, raw in enumerate(findings, start=1)
        ),
    )


_AMBIGUOUS_DECISIONS = ("fix", "issue", "ask", "reject")
_CRITICAL_SECURITY_DECISIONS = ("fix", "ask", "reject")


def parse_triage(
    text: str,
    ambiguous: Mapping[int, LensFinding],
    no_fix: frozenset[int] = frozenset(),
) -> tuple[str, dict[int, Decision]]:
    """Valida a resposta JSON da triagem (só os achados ambíguos); desvio falha sem retry.

    Ids em `no_fix` não aceitam a decisão `fix` (important já rejeitado em rodada anterior).
    """
    source = "resposta da triagem"
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise invalid(source, "sem JSON na resposta")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise invalid(source, f"JSON malformado ({error})") from None
    if not isinstance(data, dict):
        raise invalid(source, "raiz não é objeto")
    summary = data.get("summary")
    items = data.get("decisions")
    if not isinstance(summary, str):
        raise invalid(source, "summary ausente ou não é texto")
    if not isinstance(items, list):
        raise invalid(source, "decisions ausente ou não é lista")
    decisions: dict[int, Decision] = {}
    for index, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            raise invalid(source, f"decisão {index} não é objeto")
        id_, decision, reason = raw.get("id"), raw.get("decision"), raw.get("reason")
        if isinstance(id_, bool) or not isinstance(id_, int):
            raise invalid(source, f"decisão {index}: id não é inteiro")
        if not isinstance(decision, str) or not isinstance(reason, str):
            raise invalid(source, f"decisão {index}: decision e reason devem ser texto")
        if id_ not in ambiguous:
            raise invalid(source, f"id {id_} não é um achado a decidir")
        if id_ in decisions:
            raise invalid(source, f"id {id_} repetido")
        finding = ambiguous[id_]
        allowed = (
            _CRITICAL_SECURITY_DECISIONS
            if finding.lens == "security" and finding.severity == "critical"
            else _AMBIGUOUS_DECISIONS
        )
        if decision not in allowed:
            raise invalid(source, f"id {id_}: decision {decision!r} fora de {allowed}")
        if decision == "fix" and id_ in no_fix:
            raise invalid(source, f"id {id_}: fix proibido na rodada seguinte (important)")
        decisions[id_] = Decision(decision, reason[:FINDING_DETAIL_CAP])
    missing = sorted(set(ambiguous) - set(decisions))
    if missing:
        raise invalid(source, f"faltam decisões para os ids {missing}")
    return summary, decisions


def _latest_previous(f: LensFinding, history: tuple[ReviewRound, ...]):
    """Achado de mesma chave na rodada mais recente que o tem: (rodada, achado) ou None."""
    key = finding_key(f)
    for round_ in sorted(history, key=lambda r: r.number, reverse=True):
        previous = next((p for p in round_.findings if finding_key(p) == key), None)
        if previous is not None:
            return round_, previous
    return None


def mechanical_decision(
    f: LensFinding, history: tuple[ReviewRound, ...], later_round: bool = False
) -> Decision | None:
    """Decide em código os achados não ambíguos; `None` = vai para a triagem do LLM."""
    if f.severity == "minor":
        return Decision("note", "minor: só no resumo da rodada")
    found = _latest_previous(f, history)
    if found is None:
        if later_round and f.severity == "important":
            return Decision("issue", "important novo na rodada seguinte: vira follow-up")
        return None
    round_, previous = found
    if previous.decision == "fix":
        return Decision("fix", f"achado `fix` da rodada {round_.number} continua aberto")
    if previous.decision == "issue":
        if f.lens == "security" and f.severity == "critical":
            return None
        return Decision("issue", f"mesmo achado da rodada {round_.number}, já com follow-up")
    return None


def fix_allowed(f: LensFinding, history: tuple[ReviewRound, ...], later_round: bool) -> bool:
    """Falso só para important de rodada seguinte que não foi `ask` na rodada mais recente."""
    if not later_round or f.severity != "important":
        return True
    found = _latest_previous(f, history)
    return found is not None and found[1].decision == "ask"


def default_summary(reports: Sequence[LensReport]) -> str:
    return "\n".join(f"{r.lens}: {r.summary}" for r in reports)


def build_report(
    findings: Sequence[LensFinding], decisions: Mapping[int, Decision], summary: str
) -> ReviewReport:
    """Monta o ReviewReport; os ids dos achados são 1..N na ordem de `findings`."""
    missing = [i for i in range(1, len(findings) + 1) if i not in decisions]
    if missing:
        raise ValueError(f"faltam decisões para os achados {missing}")
    return ReviewReport(
        summary=summary,
        findings=tuple(
            ReviewFinding(
                lens=f.lens,
                severity=f.severity,
                file=f.file,
                line=f.line,
                title=f.title,
                detail=f.detail,
                decision=decisions[i].decision,
                reason=decisions[i].reason,
                evidence=f.evidence,
            )
            for i, f in enumerate(findings, start=1)
        ),
    )
