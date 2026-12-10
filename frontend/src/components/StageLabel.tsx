import styles from "./StageLabel.module.css";

export type Stage = "plan" | "implement" | "review" | "queued" | "done";

export const STAGE_LABELS: Record<Stage, string> = {
  plan: "Planning",
  implement: "Implementation",
  review: "Review",
  queued: "Queued",
  done: "Done",
};

// Etapa da fábrica (Figma 120:2252). Sem etapa, ou etapa desconhecida, não renderiza nada.
export function StageLabel({ stage }: { stage: string | null }) {
  if (stage == null || !Object.hasOwn(STAGE_LABELS, stage)) return null;
  const etapa = stage as Stage;
  return (
    <span className={styles.label}>
      <span className={styles.dot} data-stage={etapa} />
      {STAGE_LABELS[etapa]}
    </span>
  );
}
