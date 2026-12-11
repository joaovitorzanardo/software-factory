import { STAGE_LABELS } from "../../components/StageLabel";
import { Card } from "./Card";
import { stageSpendText } from "./format";
import styles from "./StageSpendPanel.module.css";
import type { StageSpend } from "./types";

const COR_DA_ETAPA = {
  plan: "var(--color-chart-planning)",
  implement: "var(--color-chart-implementation)",
  review: "var(--color-chart-review)",
} as const;

// Largura em % inteiro, limitada a 0–100; null ou não finito vira 0.
function largura(share: number | null): number {
  if (share == null || !Number.isFinite(share)) return 0;
  return Math.min(100, Math.max(0, Math.round(share * 100)));
}

// Painel "Where time and money go" (Figma 117:5277): mediana por issue e fatia do custo por etapa.
export function StageSpendPanel({ stages }: { stages: StageSpend[] }) {
  return (
    <Card title="Where time and money go" subtitle="Median per merged issue · share of total cost">
      {stages.map((s) => {
        const nome = STAGE_LABELS[s.stage];
        const pct = largura(s.cost_share);
        return (
          <div key={s.stage} className={styles.etapa}>
            <div className={styles.rotulos}>
              <span className={styles.nome}>{nome}</span>
              <span className={styles.valores}>{stageSpendText(s)}</span>
            </div>
            <div className={styles.trilho}>
              <div
                className={styles.barra}
                role="img"
                aria-label={`${nome}: ${pct}% of total cost`}
                data-stage={s.stage}
                style={{ width: `${pct}%`, background: COR_DA_ETAPA[s.stage] }}
              />
            </div>
          </div>
        );
      })}
    </Card>
  );
}
