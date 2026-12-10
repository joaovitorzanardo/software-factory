import type { IssueExpandedData } from "../api/types";
import { pillState, type PillState } from "./StatusPill";
import { stateTone } from "./pipeline";
import styles from "./StateBlock.module.css";

type Issue = Pick<IssueExpandedData, "state" | "status_block" | "question" | "failure">;

const TITULOS: Record<PillState, string> = {
  waiting: "Waiting for answer",
  running: "Working now",
  merged: "Merged",
  stopped: "Stopped",
  failed: "The execution failed",
  queued: "Blocked",
};

// Título, mensagem e dica de cada estado; os textos vêm prontos da API.
function textos(estado: PillState, issue: Issue): [string, string | null, string | null] {
  const bloco = issue.status_block;
  switch (estado) {
    case "waiting":
      return [issue.question?.reason_text ?? TITULOS.waiting, issue.question?.text ?? null, null];
    case "running":
      return [TITULOS.running, bloco?.activity_text ?? null, null];
    case "merged":
      return [TITULOS.merged, bloco?.outcome_text ?? null, null];
    case "stopped":
    case "queued":
      return [TITULOS[estado], bloco?.outcome_text ?? bloco?.activity_text ?? null, bloco?.resume_hint ?? null];
    case "failed":
      return [TITULOS.failed, issue.failure?.text ?? null, bloco?.retry_hint ?? null];
  }
}

// Bloco de estado do detalhe (Figma 214:5174). Sem pill, não renderiza nada.
export function StateBlock({ issue }: { issue: Issue }) {
  const estado = pillState(issue.state);
  if (estado == null) return null;
  const [titulo, mensagem, dica] = textos(estado, issue);
  return (
    <div className={styles.block} data-tone={stateTone(estado)}>
      <p className={styles.title}>{titulo}</p>
      {mensagem && <p className={styles.message}>{mensagem}</p>}
      {dica && <p className={styles.hint}>{dica}</p>}
    </div>
  );
}
