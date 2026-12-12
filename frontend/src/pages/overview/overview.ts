import type { HealthResponse } from "../../api/types";
import type { OverviewResponse } from "./types";

export type Delta = { detail?: string; trend?: "up" | "down" }; // encaixa nas props do KpiCard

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
  if (temporalDown(health, overview) || health.linear_webhook.recent) return "none";
  return overview.needs_you.length > 0 || overview.active.length > 0 ? "alert" : "empty";
}
