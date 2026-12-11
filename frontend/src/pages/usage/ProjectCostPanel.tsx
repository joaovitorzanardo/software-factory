import { formatCost } from "../../components/format";
import { Legend, Panel, STAGE_LEGEND } from "./Panel";
import { StackedBar, stageTone, type BarSegment } from "./StackedBar";
import { formatShare, plural, stageName } from "./usageFormat";
import type { UsageResponse } from "./types";
import styles from "./panels.module.css";

type Row = UsageResponse["by_project"][number];
type Props = { rows: Row[]; periodLabel: string; onSelect: (projectId: string) => void };

const ETAPAS = ["plan", "implement", "review"] as const;

function valido(n: number | null | undefined): n is number {
  return n != null && Number.isFinite(n) && n > 0;
}

// Segmentos por etapa; o % é da soma das etapas desenhadas.
function segmentos(row: Row): BarSegment[] {
  const partes = ETAPAS.map((e) => ({ e, v: row.stages[e]?.cost_usd ?? null })).filter((p) => valido(p.v));
  const soma = partes.reduce((s, p) => s + (p.v as number), 0);
  return partes.map(({ e, v }) => ({
    key: e,
    label: stageName(e),
    tone: stageTone(e),
    value: v as number,
    text: `${stageName(e)} · ${formatCost(v)} · ${formatShare((v as number) / soma)}`,
  }));
}

export function ProjectCostPanel({ rows, periodLabel, onSelect }: Props) {
  const maior = Math.max(0, ...rows.map((r) => (valido(r.cost.cost_usd) ? r.cost.cost_usd : 0)));
  return (
    <Panel
      title="Cost by project and stage"
      subtitle={`Estimated cost, ${periodLabel}. Each bar splits the project’s cost by pipeline stage.`}
      legend={<Legend items={STAGE_LEGEND} />}
    >
      <div className={styles.rows}>
        {rows.map((r) => {
          const nome = r.project ? (r.project.name ?? r.project.id) : "No project";
          const escala = valido(r.cost.cost_usd) && maior > 0 ? r.cost.cost_usd / maior : 0;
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
                <StackedBar label={nome} segments={segmentos(r)} size="project" scale={escala} />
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
