import { formatTokens } from "../../components/format";
import { parseDay, type PeriodValue } from "../../components/useFilterParams";
import type { ProjectCardData } from "./types";

const DIA = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });

// Zero vira "0" (o formatTokens compartilhado devolve traço); 999.950+ sobe para M com duas casas.
export function tokensLabel(total: number): string {
  if (total === 0) return "0";
  if (total >= 999_950) return `${(total / 1e6).toFixed(2)}M`;
  return formatTokens(total, "compact");
}

function intervalo(value: { from: string; to: string }): string {
  return `${DIA.format(parseDay(value.from))} – ${DIA.format(parseDay(value.to))}`;
}

const TITULOS = { today: "Today", week: "This week", "14d": "Last 14 days", "30d": "Last 30 days" } as const;
const COMPARACAO = { today: "today", week: "last 7 days", "14d": "last 14 days", "30d": "last 30 days" } as const;

// Título da lista.
export function periodLabel(value: PeriodValue): string {
  return value.period === "range" ? intervalo(value) : TITULOS[value.period];
}

// Complemento da taxa de falha.
export function comparisonLabel(value: PeriodValue): string {
  return value.period === "range" ? intervalo(value) : COMPARACAO[value.period];
}

// No máximo uma casa, sem ".0".
function percentual(rate: number): string {
  return `${Number((rate * 100).toFixed(1))}%`;
}

const SETAS = { up: "↑", down: "↓" } as const;

export function failureDetail(failures: ProjectCardData["failures"], period: PeriodValue): string {
  if (failures == null) return "—";
  if (failures.rate == null || !Number.isFinite(failures.rate)) return "no runs";
  const seta = failures.trend === "up" || failures.trend === "down" ? ` ${SETAS[failures.trend]}` : "";
  return `${percentual(failures.rate)}${seta} · ${comparisonLabel(period)}`;
}
