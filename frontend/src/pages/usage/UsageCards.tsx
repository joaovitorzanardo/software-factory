import { KpiCard } from "../../components/KpiCard";
import { formatCost } from "../../components/format";
import styles from "./UsageCards.module.css";
import type { UsageResponse } from "./types";
import { formatClock, formatShare, plural, tokensText } from "./usageFormat";

type Cards = UsageResponse["cards"];

function JanelaClaude({ window }: { window: NonNullable<Cards["window"]> }) {
  const pct = Math.min(100, Math.max(0, Math.round(window.utilization * 100)));
  return (
    <div
      className={styles.track}
      role="meter"
      aria-label="Claude 5h window"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
    >
      <div className={styles.fill} data-alert={String(window.alert)} style={{ width: `${pct}%` }} />
    </div>
  );
}

// Quatro cards do topo da tela Usage; os textos vêm formatados, a regra vem da API.
export function UsageCards({ cards }: { cards: Cards }) {
  const { cost, cost_per_merged_issue: merged, cost_per_issue: porIssue, window } = cards;
  const media = porIssue.mean_usd == null ? null : `mean ${formatCost(porIssue.mean_usd)}`;
  const issues = plural(porIssue.issues, "issue");
  return (
    <div className={styles.row}>
      <KpiCard label="Est. cost" value={formatCost(cost.cost_usd)} detail={tokensText(cost.total)} />
      <KpiCard
        label="Cost per merged issue"
        value={formatCost(merged.cost_usd)}
        detail={`${merged.merged} merged`}
      />
      <KpiCard
        label="Median cost per issue"
        value={formatCost(porIssue.median_usd)}
        detail={media ? `${media} · ${issues}` : issues}
      />
      <KpiCard
        label="Claude window"
        value={window ? formatShare(window.utilization) : null}
        detail={
          window
            ? `resets ${formatClock(window.resets_at)} · alert at ${formatShare(window.alert_at)}`
            : "Usage unavailable"
        }
      >
        {window && <JanelaClaude window={window} />}
      </KpiCard>
    </div>
  );
}
