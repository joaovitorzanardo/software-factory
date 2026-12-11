// Regras puras de exibição do detalhe da execução; o front só escolhe e formata o que a API entrega.
import { formatCost, formatTokens } from "../../components/format";
import { STAGE_LABELS } from "../../components/StageLabel";
import type {
  DetailCardsData,
  ExecutionDetailResponse,
  TokensBlock,
  TreeAttempt,
  TreeSession,
  TreeStage,
} from "./types";

const TRACO = "—";

const RELOGIO = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const RELOGIO_SEG = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});
const INICIO = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function valida(iso: string | null): Date | null {
  if (iso == null) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function providerName(p: string | null): string {
  if (!p) return TRACO;
  return p.charAt(0).toUpperCase() + p.slice(1);
}

export function formatClock(iso: string | null, seconds = false): string {
  const d = valida(iso);
  if (!d) return TRACO;
  return (seconds ? RELOGIO_SEG : RELOGIO).format(d);
}

export function formatStarted(iso: string | null): string {
  const d = valida(iso);
  return d ? INICIO.format(d) : TRACO;
}

export function formatShare(share: number | null, sign = false): string {
  if (share == null || !Number.isFinite(share)) return TRACO;
  const texto = share > 0 && share < 0.005 ? "<1%" : `${Math.round(share * 100)}%`;
  return sign ? `+${texto}` : texto;
}

export function tokensLine(t: TokensBlock | null): string {
  if (!t || t.total === 0) return TRACO;
  const c = (n: number) => formatTokens(n, "compact");
  return `${c(t.total)} · ${c(t.in)} in · ${c(t.output)} out`;
}

export function attemptLabel(stage: TreeStage, attempt: TreeAttempt, withLimit: boolean): string {
  if (attempt.round === 0) return STAGE_LABELS[stage.stage];
  const base = `Attempt ${attempt.round}`;
  return withLimit && stage.attempt_limit != null ? `${base} of ${stage.attempt_limit}` : base;
}

export type FlatSession = {
  session: TreeSession;
  stage: TreeStage;
  attempt: TreeAttempt;
  index: number;
  total: number;
};

export function flattenSessions(runs: TreeStage[]): FlatSession[] {
  const out: FlatSession[] = [];
  for (const stage of runs) {
    for (const attempt of stage.attempts) {
      const total = attempt.sessions.length;
      attempt.sessions.forEach((session, i) => out.push({ session, stage, attempt, index: i + 1, total }));
    }
  }
  return out;
}

// Sessão pedida (se está na árvore); senão a running (a última), senão a última da árvore.
export function resolveSelection(runs: TreeStage[], requested: string | null): string | null {
  const todas = flattenSessions(runs);
  if (todas.length === 0) return null;
  if (requested != null && todas.some((f) => f.session.key === requested)) return requested;
  const rodando = todas.filter((f) => f.session.status === "running");
  return (rodando.length > 0 ? rodando[rodando.length - 1]! : todas[todas.length - 1]!).session.key;
}

type WindowCard = { label: string; value: string; detail: string };

function cardDaSessao(s: TreeSession): WindowCard | null {
  if (s.auth_kind === "api_key") {
    return {
      label: "API key",
      value: formatCost(s.tokens?.cost_usd ?? null),
      detail: "No 5-hour window (paid per token)",
    };
  }
  if (s.window) {
    const quem = `${providerName(s.window.provider ?? s.provider)} subscription`;
    return {
      label: "5-hour window",
      value: formatShare(s.window.share),
      detail: `${quem} · resets ${formatClock(s.window.resets_at)}`,
    };
  }
  return null;
}

export function windowCard(cards: DetailCardsData, runs: TreeStage[], selectedKey: string | null): WindowCard {
  const todas = flattenSessions(runs).map((f) => f.session);
  const pos = selectedKey == null ? -1 : todas.findIndex((s) => s.key === selectedKey);
  // Sessão de IA selecionada, ou a de IA mais próxima antes dela (testes); sem seleção, a última da árvore.
  const fim = pos >= 0 ? pos : todas.length - 1;
  for (let i = fim; i >= 0; i--) {
    const s = todas[i]!;
    if (s.kind === "run_tests") continue;
    const card = cardDaSessao(s);
    if (card) return card;
    // Sessão de IA selecionada sem janela nem API key: não herda de outra.
    if (i === pos) break;
  }
  const primeiro = cards.window_share?.[0];
  if (primeiro) {
    return {
      label: "5-hour window",
      value: formatShare(primeiro.share),
      detail: `${providerName(primeiro.provider)} subscription`,
    };
  }
  return { label: "5-hour window", value: TRACO, detail: "No window data" };
}

// Relógio do Total time: o backend congela total_time_s em `queued`, então só conta com algo rodando.
export function isClockRunning(data: ExecutionDetailResponse): boolean {
  const { state, steps } = data.header;
  if (state === "running" || state === "waiting") return true;
  if (steps.some((s) => s.status === "running")) return true;
  return data.runs.some((st) => st.attempts.some((a) => a.status === "running"));
}

const ESTADOS_VIVOS = new Set(["running", "waiting", "queued"]);

export function isLive(data: ExecutionDetailResponse): boolean {
  const { state, steps } = data.header;
  if (state != null && ESTADOS_VIVOS.has(state)) return true;
  if (steps.some((s) => s.status === "running")) return true;
  return data.runs.some((st) => st.attempts.some((a) => a.status === "running"));
}
