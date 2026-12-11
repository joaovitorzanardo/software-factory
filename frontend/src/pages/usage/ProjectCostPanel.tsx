import { formatCost } from "../../components/format";
import { Legend, Panel, STAGE_LEGEND } from "./Panel";
import { StackedBar, stageSegments } from "./StackedBar";
import { formatShare, plural, validCost } from "./usageFormat";
import type { UsageResponse } from "./types";
import styles from "./panels.module.css";

type Row = UsageResponse["by_project"][number];
type Props = { rows: Row[]; periodLabel: string; onSelect: (projectId: string) => void };

export function ProjectCostPanel({ rows, periodLabel, onSelect }: Props) {
  const maior = Math.max(0, ...rows.map((r) => (validCost(r.cost.cost_usd) ? r.cost.cost_usd : 0)));
  return (
    <Panel
      title="Cost by project and stage"
      subtitle={`Estimated cost, ${periodLabel}. Each bar splits the project’s cost by pipeline stage.`}
      legend={<Legend items={STAGE_LEGEND} />}
      legendAside
    >
      <div className={styles.rows}>
        {rows.map((r) => {
          const nome = r.project ? (r.project.name ?? r.project.id) : "No project";
          const escala = validCost(r.cost.cost_usd) && maior > 0 ? r.cost.cost_usd / maior : 0;
          return (
            <div key={r.project?.id ?? "none"} className={styles.projectRow}>
              <div className={styles.projectName}>
                {r.project ? (
                  <button type="button" className={styles.nameButton} aria-label={`Filter by ${nome}`} onClick={() => onSelect(r.project!.id)}>
                    {nome}
                  </button>
                ) : (
                  <span className={styles.nameText}>{nome}</span>
                )}
                <span className={styles.count}>{plural(r.issues, "issue")}</span>
              </div>
              <div className={styles.barCell}>
                <StackedBar label={nome} segments={stageSegments(r.stages)} size="project" scale={escala} />
              </div>
              <div className={styles.projectValue}>
                <span className={styles.amount}>{formatCost(r.cost.cost_usd)}</span>
                <span className={styles.share}>{formatShare(r.share)}</span>
              </div>
            </div>
          );
        })}
      </div>
    </Panel>
  );
}
