import { formatCost, formatTokens } from "../../components/format";
import { Legend, Panel, type LegendItem } from "./Panel";
import { StackedBar, type BarSegment, type BarTone } from "./StackedBar";
import { formatShare, stageName } from "./usageFormat";
import type { UsageResponse } from "./types";
import styles from "./panels.module.css";

type Props = { rows: UsageResponse["token_mix"]; note: string | null };
type Parte = { tone: BarTone; label: string; campo: "input" | "cache_write" | "cache_read" | "output" };

const PARTES: Parte[] = [
  { tone: "input", label: "Input", campo: "input" },
  { tone: "cache_write", label: "Cache write", campo: "cache_write" },
  { tone: "cache_read", label: "Cache read", campo: "cache_read" },
  { tone: "output", label: "Output", campo: "output" },
];
const LEGENDA: LegendItem[] = PARTES.map(({ tone, label }) => ({ tone, label }));
const MIN_INTERNO = 0.1;

function segmentos(row: Props["rows"][number]): BarSegment[] {
  const soma = PARTES.reduce((s, p) => s + (Number.isFinite(row.tokens[p.campo]) ? Math.max(0, row.tokens[p.campo]) : 0), 0);
  return PARTES.map((p) => {
    const v = row.tokens[p.campo];
    const frac = soma > 0 && Number.isFinite(v) ? v / soma : 0;
    return {
      key: p.tone,
      label: p.label,
      tone: p.tone,
      value: v,
      text: `${p.label} · ${formatTokens(v)} · ${formatShare(frac)}`,
      inner: frac >= MIN_INTERNO ? formatShare(frac) : undefined,
    };
  });
}

export function TokenMixPanel({ rows, note }: Props) {
  return (
    <Panel title="Token mix by stage" subtitle="Share of each stage’s tokens" legend={<Legend items={LEGENDA} />} note={note}>
      <div className={styles.mixRows}>
        {rows.map((r) => (
          <div key={r.stage} className={styles.mixRow}>
            <span className={styles.mixLabel}>{stageName(r.stage)}</span>
            <div className={styles.barCell}>
              <StackedBar label={stageName(r.stage)} segments={segmentos(r)} size="mix" />
            </div>
          </div>
        ))}
      </div>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Stage</th>
            <th scope="col">Cost</th>
            <th scope="col">Sessions</th>
            <th scope="col">$ / session</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.stage}>
              <td>{stageName(r.stage)}</td>
              <td>{formatCost(r.tokens.cost_usd)}</td>
              <td>{r.sessions}</td>
              <td>{formatCost(r.cost_per_session_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
