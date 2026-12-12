import { Button, ExternalLinkButton } from "../../components/Button";
import { MetaLine } from "../../components/MetaLine";
import { StateBlock } from "../../components/StateBlock";
import { Stepper } from "../../components/Stepper";
import { pillState } from "../../components/StatusPill";
import { diffUrl, prUrl } from "./executionLinks";
import styles from "./ExpandedRow.module.css";
import type { ExecutionItem } from "./types";

type ExpandedRowProps = {
  item: ExecutionItem;
  now: Date;
  onOpenExecution: (identifier: string) => void;
  onAnswer: (identifier: string) => void;
};

// Conteúdo da linha aberta (Figma 214:5120): stepper, bloco de estado, metadados e ações por estado.
export function ExpandedRow({ item, now, onOpenExecution, onAnswer }: ExpandedRowProps) {
  const estado = pillState(item.state);
  const diff = diffUrl(item);
  const pr = prUrl(item);
  const verDiff = diff ? (
    <ExternalLinkButton href={diff} size="small" arrow={false}>
      View diff
    </ExternalLinkButton>
  ) : null;
  return (
    <div className={styles.expanded}>
      <Stepper issue={item} now={now} />
      <StateBlock issue={item} />
      <MetaLine issue={item} />
      {/* Cliques na barra não sobem até a linha da tabela (não recolhem a linha). */}
      <div className={styles.actions} role="group" aria-label="Actions" onClick={(e) => e.stopPropagation()}>
        {estado === "waiting" && item.question?.answerable && !item.question.merge_approval && (
          <Button variant="primary" size="small" onClick={() => onAnswer(item.identifier)}>
            Answer
          </Button>
        )}
        {(estado === "waiting" || estado === "running" || estado === "stopped") && verDiff}
        {estado === "merged" && pr && (
          <ExternalLinkButton href={pr} size="small">
            View PR
          </ExternalLinkButton>
        )}
        <span className={styles.spacer} />
        <Button size="small" onClick={() => onOpenExecution(item.identifier)}>
          Open execution →
        </Button>
      </div>
    </div>
  );
}
