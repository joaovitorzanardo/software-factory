import type { StepStatus } from "../api/types";
import { stepTone } from "./pipeline";
import styles from "./TrackNode.module.css";

// Nó de 18x18 de uma etapa (Figma 117:3577); decorativo, o texto da etapa carrega o significado.
export function TrackNode({ status }: { status: StepStatus }) {
  return <span className={styles.node} data-node={status} data-tone={stepTone(status)} aria-hidden="true" />;
}
