import { Fragment } from "react";
import type { IssueExpandedData } from "../api/types";
import { displaySteps, stepDetail, stepTone } from "./pipeline";
import { STAGE_LABELS } from "./StageLabel";
import { TrackNode } from "./TrackNode";
import styles from "./Stepper.module.css";

const ATUAIS = ["running", "waiting", "failed", "stopped"];
const COM_TOM = ["running", "waiting", "failed"];

// Quatro etapas ligadas por linhas (Figma 214:5154); sem moldura.
export function Stepper({ issue, now = new Date() }: { issue: Pick<IssueExpandedData, "state" | "steps" | "stages" | "status_block">; now?: Date }) {
  const passos = displaySteps(issue.steps, issue.state);
  const ctx = { state: issue.state, stages: issue.stages, outcome: issue.status_block?.outcome, now };
  return (
    <ol className={styles.stepper}>
      {passos.map((passo, i) => {
        const detalhe = stepDetail(passo, passos, ctx);
        return (
          <Fragment key={passo.stage}>
            {i > 0 && <li role="presentation" className={styles.connector} data-connector={passos[i - 1].status === "done" ? "done" : "pending"} />}
            <li className={styles.step} aria-current={ATUAIS.includes(passo.status) ? "step" : undefined}>
              <TrackNode status={passo.status} />
              <span className={styles.label} data-pending={passo.status === "not_started" || undefined}>{STAGE_LABELS[passo.stage]}</span>
              {detalhe != null && (
                <span className={styles.detail} data-tone={COM_TOM.includes(passo.status) ? stepTone(passo.status) : undefined}>{detalhe}</span>
              )}
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}
