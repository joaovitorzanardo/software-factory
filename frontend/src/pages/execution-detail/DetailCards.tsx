import { KpiCard } from "../../components/KpiCard";
import { formatCost, formatDuration, formatTokens } from "../../components/format";
import styles from "./DetailCards.module.css";
import { formatShare, formatStarted, isClockRunning, providerName, windowCard } from "./detail";
import type { ExecutionDetailResponse } from "./types";
import { useElapsed } from "./useExecutionDetail";

function sessionsDetail(porProvedor: Record<string, number>): string | undefined {
  const pares = Object.entries(porProvedor).sort((a, b) => b[1] - a[1]);
  const total = pares.reduce((soma, [, n]) => soma + n, 0);
  if (total === 0) return undefined;
  const quem = pares.map(([p, n]) => `${n} ${providerName(p)}`).join(", ");
  return `${total} AI ${total === 1 ? "session" : "sessions"} · ${quem}`;
}

// Cinco cards do topo do detalhe (Figma 117:4563); a regra de cada número vem da API.
export function DetailCards({ data, selectedKey }: { data: ExecutionDetailResponse; selectedKey: string | null }) {
  const { cards, header, runs } = data;
  const decorrido = useElapsed(cards.total_time_s, isClockRunning(data));
  const c = (n: number) => formatTokens(n, "compact");
  const t = cards.tokens;
  const partesTokens = [`${c(t.in)} in`, `${c(t.output)} out`];
  if (t.cache_read_pct != null) partesTokens.push(`${formatShare(t.cache_read_pct)} cache read`);
  const temTokens = t.total > 0;
  const limite = header.steps.find((s) => s.stage === "implement")?.attempt_limit ?? null;
  const janela = windowCard(cards, runs, selectedKey);

  return (
    <div className={styles.row}>
      <KpiCard
        label="Total time"
        value={decorrido == null ? null : formatDuration(decorrido)}
        detail={header.started_at ? `since ${formatStarted(header.started_at)}` : undefined}
      />
      <KpiCard label="Tokens" value={formatTokens(t.total, "compact")} detail={temTokens ? partesTokens.join(" · ") : undefined} />
      <KpiCard label="Estimated cost" value={formatCost(cards.cost.cost_usd)} detail={sessionsDetail(cards.cost.sessions_by_provider)} />
      <KpiCard label={janela.label} value={janela.value} detail={janela.detail} />
      <KpiCard
        label="Fix attempts"
        value={limite == null ? String(cards.fix_attempts) : `${cards.fix_attempts} of ${limite}`}
        detail={limite == null ? undefined : `Asks you in Linear after ${limite}`}
      />
    </div>
  );
}
