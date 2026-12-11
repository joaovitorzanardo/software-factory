import type { HealthResponse } from "../../api/types";
import type { OverviewResponse } from "./types";

export type Delta = { detail?: string; trend?: "up" | "down" }; // encaixa nas props do KpiCard

const MIN = 60_000;
const HORA = 60 * MIN;
const DIA = 24 * HORA;

// Tempo decorrido: dias com horas (a hora zerada some), depois só horas, depois só minutos.
function decorrido(ms: number): string {
  if (ms < MIN) return "<1m";
  if (ms >= DIA) {
    const d = Math.floor(ms / DIA);
    const h = Math.floor((ms % DIA) / HORA);
    return h > 0 ? `${d}d ${h}h` : `${d}d`;
  }
  if (ms >= HORA) return `${Math.floor(ms / HORA)}h`;
  return `${Math.floor(ms / MIN)}m`;
}

// Tempo restante: uma unidade só, arredondada para baixo.
function restante(ms: number): string {
  if (ms < MIN) return "<1m";
  if (ms >= DIA) return `${Math.floor(ms / DIA)}d`;
  if (ms >= HORA) return `${Math.floor(ms / HORA)}h`;
  return `${Math.floor(ms / MIN)}m`;
}

function parse(iso: string | null): number | null {
  if (iso == null) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : t;
}

export function waitingText(since: string | null, expiresAt: string | null, now: Date): string {
  const agora = now.getTime();
  const inicio = parse(since);
  const fim = parse(expiresAt);
  const partes: string[] = [];
  // Relógio adiantado (início no futuro) não gera tempo negativo.
  if (inicio != null) partes.push(`waiting ${decorrido(Math.max(0, agora - inicio))}`);
  if (fim != null) partes.push(fim <= agora ? "timing out now" : `times out in ${restante(fim - agora)}`);
  return partes.join(" · ");
}

export function countDelta(current: number | null, previous: number | null): Delta {
  if (current == null || previous == null) return {};
  const diff = current - previous;
  if (diff === 0) return { detail: "same as last week" };
  return { detail: `${Math.abs(diff)} vs last week`, trend: diff > 0 ? "up" : "down" };
}

export function costDelta(current: number | null, previous: number | null): Delta {
  if (current == null || previous == null || previous === 0) return {};
  const pct = Math.round((Math.abs(current - previous) / previous) * 100);
  if (pct === 0) return { detail: "same as last week" };
  return { detail: `${pct}% vs last week`, trend: current > previous ? "up" : "down" };
}

export function temporalDown(health: HealthResponse | null, overview: OverviewResponse | null): boolean {
  return health?.temporal === "unreachable" || overview?.temporal_available === false;
}

export type WebhookNotice = "none" | "alert" | "empty";

// Sem webhook recente só importa com o Temporal de pé; com trabalho em andamento vira alerta, sem ele só estado vazio.
export function webhookNotice(health: HealthResponse | null, overview: OverviewResponse | null): WebhookNotice {
  if (!health || !overview) return "none";
  if (health.temporal !== "ok" || health.linear_webhook.recent) return "none";
  return overview.needs_you.length > 0 || overview.active.length > 0 ? "alert" : "empty";
}
