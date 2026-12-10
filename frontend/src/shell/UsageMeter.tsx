import type { HeaderWindow } from "../api/types";
import styles from "./UsageMeter.module.css";

// Hora local no formato 24 h do mock (HH:mm).
const HORA = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });

function percentual(utilization: number): number {
  return Math.min(100, Math.max(0, Math.round(utilization * 100)));
}

// Medidor da janela de 5 h do Claude. O Warning vem só do `alert` da API.
export function UsageMeter({ window }: { window: HeaderWindow | null }) {
  if (!window) {
    return (
      <div className={`${styles.meter} ${styles.unavailable}`} data-testid="usage-meter" data-variant="unavailable">
        <span className={styles.trackDashed} aria-hidden="true" />
        <span className={styles.text}>Usage unavailable</span>
      </div>
    );
  }
  const pct = percentual(window.utilization);
  const variante = window.alert ? "warning" : "normal";
  const reset = HORA.format(new Date(window.resets_at));
  return (
    <div className={`${styles.meter} ${styles[variante]}`} data-testid="usage-meter" data-variant={variante}>
      <span
        className={styles.track}
        role="meter"
        aria-label="Claude 5h window"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <span className={styles.fill} style={{ width: `${pct}%` }} />
      </span>
      <span className={styles.text}>
        Claude {pct}% · resets {reset}
      </span>
    </div>
  );
}
