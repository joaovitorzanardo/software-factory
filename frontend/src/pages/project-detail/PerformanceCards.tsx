import { KpiCard } from "../../components/KpiCard";
import { formatCost } from "../../components/format";
import { costDelta, countDelta, formatRate, formatSpan, pointsDelta, spanDelta } from "./format";
import styles from "./PerformanceCards.module.css";
import type { Performance } from "./types";

// Seção Performance (Figma 117:5225 e 117:5229): cinco KPIs do período contra o anterior.
export function PerformanceCards({ performance: p }: { performance: Performance }) {
  const contagem = (v: number | null) => (v == null ? null : String(v));
  return (
    <section className={styles.secao}>
      <div className={styles.titulo}>
        <h2 className={styles.nome}>Performance</h2>
        <p className={styles.subtitulo}>Last 14 days · compared with the 14 days before</p>
      </div>
      <div className={styles.grade}>
        <KpiCard variant="stat" label="Merged issues" value={contagem(p.merged.current)} {...countDelta(p.merged)} />
        <KpiCard
          variant="stat"
          label="Median cycle time"
          value={p.cycle_time_median_s.current == null ? null : formatSpan(p.cycle_time_median_s.current)}
          {...spanDelta(p.cycle_time_median_s)}
        />
        <KpiCard
          variant="stat"
          label="First-pass green"
          value={p.first_pass_green.current == null ? null : formatRate(p.first_pass_green.current)}
          {...pointsDelta(p.first_pass_green)}
        />
        <KpiCard
          variant="stat"
          label="Human interventions"
          value={contagem(p.human_interventions.current)}
          {...countDelta(p.human_interventions)}
        />
        <KpiCard
          variant="stat"
          label="Cost per merged issue"
          value={p.cost_per_merged_usd.current == null ? null : formatCost(p.cost_per_merged_usd.current)}
          {...costDelta(p.cost_per_merged_usd)}
        />
      </div>
    </section>
  );
}
