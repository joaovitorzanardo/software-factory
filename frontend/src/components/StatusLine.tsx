import { pillState, PILL_LABELS } from "./StatusPill";
import { stateTone } from "./pipeline";
import styles from "./StatusLine.module.css";

// Estado da issue em uma linha, com glifo por tom (Figma 196:4928). Sem pill, não renderiza nada.
export function StatusLine({ state }: { state: string | null }) {
  const estado = pillState(state);
  if (estado == null) return null;
  const tom = stateTone(estado);
  return (
    <span className={styles.line} data-tone={tom}>
      {tom !== "neutral" && <span className={styles.glyph} data-glyph={tom} aria-hidden="true" />}
      <span className={styles.text}>{PILL_LABELS[estado]}</span>
    </span>
  );
}
