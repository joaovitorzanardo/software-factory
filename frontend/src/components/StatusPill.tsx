import { LiveDot } from "./LiveDot";
import styles from "./StatusPill.module.css";

export type PillState = "running" | "waiting" | "stopped" | "failed" | "merged" | "queued";

export const PILL_LABELS: Record<PillState, string> = {
  running: "Running",
  waiting: "Waiting for answer",
  stopped: "Stopped",
  failed: "Failed",
  merged: "Merged",
  queued: "Queued",
};

type Attempt = { n: number; limit: number } | null;

// Só os seis estados do Figma; qualquer outro valor da API vira null (sem pill).
export function pillState(state: string | null | undefined): PillState | null {
  return state != null && Object.hasOwn(PILL_LABELS, state) ? (state as PillState) : null;
}

// Status da issue (Figma 120:2242). No Running o LiveDot fica fora do pill, como irmão com gap 6.
export function StatusPill({ state, attempt }: { state: PillState; attempt?: Attempt }) {
  const texto = state === "running" && attempt ? `${PILL_LABELS.running} · attempt ${attempt.n}/${attempt.limit}` : PILL_LABELS[state];
  const pill = (
    <span className={styles.pill} data-state={state} data-testid="status-pill">
      {texto}
    </span>
  );
  if (state !== "running") return pill;
  return (
    <span className={styles.running}>
      <LiveDot />
      {pill}
    </span>
  );
}

// Célula de tabela: traço quando o estado não tem pill.
export function StatusCell({ state, attempt }: { state: string | null; attempt?: Attempt }) {
  const estado = pillState(state);
  return estado ? <StatusPill state={estado} attempt={attempt} /> : <span className={styles.vazio}>—</span>;
}
