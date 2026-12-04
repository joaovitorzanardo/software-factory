"""KPIs de consumo por issue (PER-45), lidos do `TOKEN_USAGE_DB`: custo, merge, rodadas de review,
aprovação na 1ª rodada e % de achados `reject`, além do custo por tipo de sessão.

Só leitura: não abre `TokenStore` (que criaria ou migraria o schema). Banco v3 ainda não migrado,
sem as tabelas `review_rounds` e `issue_merges` e sem `session_kind`, conta como sem reviews, sem
merges e com tipo desconhecido."""

import argparse
import os
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date

from dotenv import load_dotenv

from software_factory.storage import connect

UNKNOWN_KIND = "desconhecido"


@dataclass(frozen=True)
class IssueKpi:
    issue_id: str
    identifier: str | None
    sessions: int
    cost_usd: float | None
    merged: bool
    review_rounds: int
    # None = issue sem review concluída (fica fora da taxa).
    first_round_approved: bool | None
    findings: int
    rejected: int

    @property
    def reject_pct(self) -> float | None:
        return self.rejected / self.findings if self.findings else None


@dataclass(frozen=True)
class KpiSummary:
    issues: int
    merged: int
    cost_per_merged_usd: float | None
    rounds_per_issue: float | None
    first_round_approval: float | None
    reject_pct: float | None


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _issues_since(since: str | None) -> tuple[str, tuple]:
    """`HAVING` das issues cuja primeira sessão é de `since` em diante."""
    return ("HAVING MIN(recorded_at) >= ?", (since,)) if since else ("", ())


def issue_kpis(path: str, since: str | None = None) -> list[IssueKpi]:
    """Uma linha por issue com sessão; a issue de primeira sessão mais antiga vem primeiro."""
    having, params = _issues_since(since)
    with closing(connect(path)) as conn:
        tables = _tables(conn)
        issues = conn.execute(
            "SELECT issue_id, COUNT(*), SUM(cost_usd) FROM sessions GROUP BY issue_id"
            f" {having} ORDER BY MIN(recorded_at), issue_id",
            params,
        ).fetchall()
        rounds: dict[str, list[tuple]] = {}
        if "review_rounds" in tables:
            for issue_id, *row in conn.execute(
                "SELECT issue_id, round, recorded_at, fix, ask, issue, note, reject"
                " FROM review_rounds ORDER BY recorded_at"
            ):
                rounds.setdefault(issue_id, []).append(tuple(row))
        merges: dict[str, str] = {}
        if "issue_merges" in tables:
            merges = dict(conn.execute("SELECT issue_id, identifier FROM issue_merges"))
    kpis = []
    for issue_id, sessions, cost in issues:
        issue_rounds = rounds.get(issue_id, [])
        first = [r for r in issue_rounds if r[0] == 1]  # já em ordem de `recorded_at`
        approved = None
        if issue_rounds:
            approved = bool(first) and first[0][2] == 0 and first[0][3] == 0
        kpis.append(
            IssueKpi(
                issue_id=issue_id,
                identifier=merges.get(issue_id),
                sessions=sessions,
                cost_usd=cost,
                merged=issue_id in merges,
                review_rounds=len(issue_rounds),
                first_round_approved=approved,
                findings=sum(sum(r[2:]) for r in issue_rounds),
                rejected=sum(r[6] for r in issue_rounds),
            )
        )
    return kpis


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize(kpis: Sequence[IssueKpi]) -> KpiSummary:
    """Taxas só sobre quem tem o dado: rodadas e aprovação com review, reject com achados."""
    merged = [k for k in kpis if k.merged]
    reviewed = [k for k in kpis if k.review_rounds > 0]
    with_findings = [k for k in kpis if k.findings > 0]
    findings = sum(k.findings for k in with_findings)
    return KpiSummary(
        issues=len(kpis),
        merged=len(merged),
        # Soma dos custos conhecidos ÷ mergeadas; nenhuma com custo conhecido (Codex) → None.
        cost_per_merged_usd=(
            _mean([k.cost_usd or 0.0 for k in merged])
            if any(k.cost_usd is not None for k in merged)
            else None
        ),
        rounds_per_issue=_mean([k.review_rounds for k in reviewed]),
        first_round_approval=_mean([float(bool(k.first_round_approved)) for k in reviewed]),
        reject_pct=sum(k.rejected for k in with_findings) / findings if findings else None,
    )


def cost_by_kind(path: str, since: str | None = None) -> list[tuple[str, int, float | None]]:
    """`(tipo, sessões, custo)` por tipo de sessão, custo maior primeiro; sem tipo = desconhecido."""
    having, params = _issues_since(since)
    where = (
        f"WHERE issue_id IN (SELECT issue_id FROM sessions GROUP BY issue_id {having})"
        if since
        else ""
    )
    with closing(connect(path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
        # Banco v3 ainda não migrado (sem `session_kind`): tudo desconhecido.
        kind = "session_kind" if "session_kind" in columns else "NULL"
        rows = conn.execute(
            f"SELECT {kind}, COUNT(*), SUM(cost_usd) FROM sessions"
            f" {where} GROUP BY 1",
            params,
        ).fetchall()
    result = [(kind or UNKNOWN_KIND, count, cost) for kind, count, cost in rows]
    return sorted(result, key=lambda r: (-(r[2] or 0.0), r[0]))


def _usd(value: float | None) -> str:
    return "-" if value is None else "US$ " + f"{value:.2f}".replace(".", ",")


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}".replace(".", ",")


def _yes_no(value: bool | None) -> str:
    return "-" if value is None else ("sim" if value else "não")


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(header)]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in (header, *rows)
    ]


def render(
    kpis: Sequence[IssueKpi],
    summary: KpiSummary,
    by_kind: Sequence[tuple[str, int, float | None]],
) -> str:
    """Tabela em texto puro: uma linha por issue, o resumo e o custo por tipo de sessão."""
    lines = ["KPIs por issue"]
    if kpis:
        lines += _table(
            ("Issue", "Custo", "Mergeada", "Rodadas", "1ª rodada", "Reject"),
            [
                (
                    k.identifier or k.issue_id[:8],
                    _usd(k.cost_usd),
                    _yes_no(k.merged),
                    str(k.review_rounds),
                    _yes_no(k.first_round_approved),
                    _pct(k.reject_pct),
                )
                for k in kpis
            ],
        )
    else:
        lines.append("nenhuma sessão registrada")
    lines += [
        "",
        "Resumo",
        f"  issues: {summary.issues}, mergeadas: {summary.merged}",
        f"  custo por issue mergeada: {_usd(summary.cost_per_merged_usd)}",
        f"  rodadas de review por issue: {_number(summary.rounds_per_issue)}",
        f"  aprovação na 1ª rodada: {_pct(summary.first_round_approval)}",
        f"  achados reject: {_pct(summary.reject_pct)}",
    ]
    if by_kind:
        lines += ["", "Custo por tipo de sessão"]
        lines += _table(
            ("Tipo", "Sessões", "Custo"),
            [(kind, str(count), _usd(cost)) for kind, count, cost in by_kind],
        )
    return "\n".join(lines) + "\n"


def _since(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"data inválida (use AAAA-MM-DD): {value}") from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="software-factory-kpis",
        description="KPIs de consumo por issue e custo por tipo de sessão (banco de tokens).",
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("TOKEN_USAGE_DB", "token_usage.db"),
        help="banco de tokens (default: TOKEN_USAGE_DB ou token_usage.db)",
    )
    parser.add_argument(
        "--since",
        type=_since,
        help="só issues cuja primeira sessão é desta data em diante (AAAA-MM-DD)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = _parser().parse_args(argv)
    # Sem o arquivo, o sqlite criaria um banco vazio: avisa e sai.
    if not os.path.exists(args.db):
        print(f"banco de tokens não encontrado: {args.db}", file=sys.stderr)
        return 1
    try:
        kpis = issue_kpis(args.db, args.since)
        by_kind = cost_by_kind(args.db, args.since)
    except sqlite3.Error as error:
        print(f"erro ao ler {args.db}: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(render(kpis, summarize(kpis), by_kind))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
