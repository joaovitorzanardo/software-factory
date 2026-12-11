import { formatCost } from "../../components/format";
import { StageLabel } from "../../components/StageLabel";
import { Panel } from "./Panel";
import { StackedBar, stageTone } from "./StackedBar";
import { formatShare } from "./usageFormat";
import type { UsageResponse } from "./types";
import styles from "./panels.module.css";

type Props = { groups: UsageResponse["by_kind"]; note: string | null };

function valor(n: number | null): number {
  return n != null && Number.isFinite(n) && n > 0 ? n : 0;
}

export function PipelinePanel({ groups, note }: Props) {
  const total = groups.reduce((s, g) => s + valor(g.cost.cost_usd), 0);
  const maior = Math.max(0, ...groups.flatMap((g) => g.kinds.map((k) => valor(k.cost.cost_usd))));
  return (
    <Panel title="Where in the pipeline" subtitle="Cost by session type, grouped by stage · $ · sessions" note={note}>
      <div className={styles.groups}>
        {groups.map((g) => (
          <div key={g.stage} className={styles.group}>
            <div className={styles.groupHeader}>
              {g.stage === "plan" || g.stage === "implement" || g.stage === "review" ? (
                <StageLabel stage={g.stage} />
              ) : (
                <span className={styles.rawStage}>{g.stage}</span>
              )}
              <span className={styles.groupTotal}>{formatCost(g.cost.cost_usd)}</span>
            </div>
            {g.kinds.map((k) => {
              const v = valor(k.cost.cost_usd);
              return (
                <div key={k.kind} className={styles.kindRow}>
                  <span className={styles.kindLabel} title={k.label}>
                    {k.label}
                  </span>
                  <div className={styles.barCell}>
                    <StackedBar
                      label={k.label}
                      size="kind"
                      scale={maior > 0 ? v / maior : 0}
                      segments={[
                        {
                          key: k.kind,
                          label: k.label,
                          tone: stageTone(g.stage),
                          value: v,
                          text: `${k.label} · ${formatCost(k.cost.cost_usd)} · ${formatShare(total > 0 ? v / total : null)}`,
                        },
                      ]}
                    />
                  </div>
                  <span className={styles.kindValue}>
                    <span className={styles.amount}>{formatCost(k.cost.cost_usd)}</span>
                    <span className={styles.count}>· {k.sessions}</span>
                  </span>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </Panel>
  );
}

