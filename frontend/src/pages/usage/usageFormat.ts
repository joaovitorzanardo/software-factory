import { STAGE_LABELS } from "../../components/StageLabel";
import { parseDay, type PeriodValue } from "../../components/useFilterParams";

const TRACO = "—";
const DIA_CURTO = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });
const HORA = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });

// 0.408 -> "41%"; sem valor -> traço.
export function formatShare(share: number | null): string {
  if (share == null || !Number.isFinite(share)) return TRACO;
  return `${Math.round(share * 100)}%`;
}

// 4.14 -> "4.1×".
export function formatMultiple(m: number): string {
  return `${m.toFixed(1)}×`;
}

// Hora local, 24 h; data inválida vira traço.
export function formatClock(iso: string): string {
  const tempo = Date.parse(iso);
  return Number.isNaN(tempo) ? TRACO : HORA.format(tempo);
}

export function plural(n: number, um: string, varios = `${um}s`): string {
  return `${n} ${n === 1 ? um : varios}`;
}

// 24_800_000 -> "24.8M tokens"; zero -> "0 tokens".
export function tokensText(total: number): string {
  if (!Number.isFinite(total) || total <= 0) return "0 tokens";
  if (total >= 1_000_000) return `${(total / 1_000_000).toFixed(1)}M tokens`;
  if (total >= 1000) return `${(total / 1000).toFixed(1)}K tokens`;
  return `${total} tokens`;
}

export function stageName(stage: string): string {
  return Object.hasOwn(STAGE_LABELS, stage) ? STAGE_LABELS[stage as keyof typeof STAGE_LABELS] : stage;
}

const PRESETS = {
  today: "today",
  week: "this week",
  "14d": "last 14 days",
  "30d": "last 30 days",
} as const;

export function periodText(p: PeriodValue): string {
  if (p.period !== "range") return PRESETS[p.period];
  return `${DIA_CURTO.format(parseDay(p.from))} – ${DIA_CURTO.format(parseDay(p.to))}`;
}

// Custo utilizável: número finito e positivo (null, NaN e 0 ficam de fora).
export function validCost(n: number | null | undefined): n is number {
  return n != null && Number.isFinite(n) && n > 0;
}
