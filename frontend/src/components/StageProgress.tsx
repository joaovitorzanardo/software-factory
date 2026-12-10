import type { PipelineStep } from "../api/types";
import { displaySteps, stepTone } from "./pipeline";
import styles from "./StageProgress.module.css";
import { STAGE_LABELS } from "./StageLabel";

// Quatro segmentos, um por etapa (Figma 196:4908); merged pinta tudo de verde.
export function StageProgress({ steps, state }: { steps: PipelineStep[]; state: string | null }) {
  const passos = displaySteps(steps, state);
  const nome = passos.map((p) => `${STAGE_LABELS[p.stage]} ${p.status.replace("_", " ")}`).join(", ");
  return (
    <span className={styles.progress} role="img" aria-label={nome}>
      {passos.map((p) => (
        <span key={p.stage} className={styles.segment} data-tone={stepTone(p.status)} />
      ))}
    </span>
  );
}
