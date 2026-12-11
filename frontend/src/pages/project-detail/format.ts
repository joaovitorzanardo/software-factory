import { formatCost } from "../../components/format";
import type { Pair, ProjectHeader, StageSpend, UpNextItem } from "./types";

export type Delta = { detail?: string; trend?: "up" | "down" };

const TRACO = "—";
const MENOS = "−"; // U+2212
const VS_ANTERIOR = " vs previous 14 days";
const IGUAL = "Same as previous 14 days";

// Valores não finitos contam como null.
function num(v: number | null | undefined): number | null {
  return v == null || !Number.isFinite(v) ? null : v;
}

function diff(p: Pair): number | null {
  const atual = num(p.current);
  const anterior = num(p.previous);
  return atual == null || anterior == null ? null : atual - anterior;
}

// 45s, 14m, 2h 06m (sem segundos acima de 1 min).
export function formatSpan(seconds: number | null): string {
  const s = num(seconds);
  if (s == null) return TRACO;
  const total = Math.max(0, Math.floor(s));
  if (total < 60) return `${total}s`;
  if (total < 3600) return `${Math.floor(total / 60)}m`;
  const minutos = Math.floor((total % 3600) / 60);
  return `${Math.floor(total / 3600)}h ${String(minutos).padStart(2, "0")}m`;
}

export function formatSince(iso: string): string {
  const tempo = Date.parse(iso);
  if (Number.isNaN(tempo)) return TRACO;
  return new Date(tempo).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

export function headerMeta(h: ProjectHeader): string[] {
  const itens: string[] = [];
  if (h.prefix) itens.push(`Linear project ${h.prefix}`);
  if (h.repo) itens.push(`Repo ${h.repo}`);
  if (h.default_branch) itens.push(`Default branch ${h.default_branch}`);
  if (h.done.since) {
    const n = h.done.merged;
    itens.push(`${n} ${n === 1 ? "issue" : "issues"} done by the factory since ${formatSince(h.done.since)}`);
  }
  return itens;
}

export function countDelta(p: Pair): Delta {
  const d = diff(p);
  if (d == null) return {};
  if (d === 0) return { detail: IGUAL };
  return { detail: `${d > 0 ? "+" : MENOS}${Math.abs(d)}${VS_ANTERIOR}` };
}

export function spanDelta(p: Pair): Delta {
  const d = diff(p);
  if (d == null) return {};
  if (d === 0) return { detail: IGUAL };
  return { detail: `${formatSpan(Math.abs(d))}${VS_ANTERIOR}`, trend: d > 0 ? "up" : "down" };
}

// Pontos percentuais inteiros; arredonda antes de comparar com zero.
export function pointsDelta(p: Pair): Delta {
  const d = diff(p);
  if (d == null) return {};
  const pp = Math.round(d * 100);
  if (pp === 0) return { detail: IGUAL };
  return { detail: `${pp > 0 ? "+" : MENOS}${Math.abs(pp)} pp${VS_ANTERIOR}` };
}

export function costDelta(p: Pair): Delta {
  const d = diff(p);
  if (d == null) return {};
  const texto = formatCost(Math.abs(d));
  if (texto === "$0.00") return { detail: IGUAL };
  return { detail: `${d > 0 ? "+" : MENOS}${texto}${VS_ANTERIOR}` };
}

export function formatRate(rate: number | null): string {
  const r = num(rate);
  return r == null ? TRACO : `${Math.round(r * 100)}%`;
}

export function inTodoLabel(seconds: number): string {
  const s = Math.max(0, Math.floor(num(seconds) ?? 0));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

export function upNextMeta(item: UpNextItem): string {
  const partes = [item.type];
  if (item.priority.value !== 0 && item.priority.label) partes.push(item.priority.label);
  if (item.blocked_by.length > 0) {
    partes.push(`waits for ${item.blocked_by.map((b) => b.identifier).join(", ")}`);
  } else {
    const tempo = inTodoLabel(item.in_todo_s);
    partes.push(tempo === "just now" ? "in To Do just now" : `in To Do for ${tempo}`);
  }
  return partes.join(" · ");
}

export function upNextSubtitle(count: number, total: number | null): string {
  const t = num(total);
  const issues = t == null ? (count === 1 ? "issue" : "issues") : "issues";
  const quanto = t == null ? `${count}` : `${count} of ${t}`;
  return `Next ${quanto} ${issues} in To Do · ordered by Linear priority, then created date`;
}

export function stageSpendText(s: StageSpend): string {
  const share = num(s.cost_share);
  return [formatSpan(s.time_median_s), formatCost(s.cost_median_usd), share == null ? TRACO : `${Math.round(share * 100)}%`].join(" · ");
}

export function linkText(url: string): string {
  return url.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").replace(/\/+$/, "");
}
