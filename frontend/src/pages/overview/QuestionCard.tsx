import { Link } from "react-router";
import { Button } from "../../components/Button";
import { StageLabel } from "../../components/StageLabel";
import { executionPath } from "../../shell/pages";
import { waitingText } from "../../components/format";
import type { NeedsYouItem } from "./types";
import styles from "./QuestionCard.module.css";

type Props = {
  item: NeedsYouItem;
  now: Date;
  temporalDown: boolean;
  onAnswer: (item: NeedsYouItem) => void;
  onApproveMerge: (item: NeedsYouItem) => void;
};

// Linha de pergunta pendente (Figma 122:2333). A linha toda leva à execução pelo ::after do título.
export function QuestionCard({ item, now, temporalDown, onAnswer, onApproveMerge }: Props) {
  // Pergunta órfã (sem workflow) não tem ação; com o Temporal fora, as ações aparecem desabilitadas.
  const acoes = item.answerable || temporalDown;
  return (
    <div className={styles.card} data-testid="question-card" data-urgent={item.expires_soon ? "true" : undefined}>
      {item.title != null && <span className={styles.identifier}>{item.identifier}</span>}
      <div className={styles.body}>
        <Link className={styles.title} to={executionPath(item.identifier)}>
          {item.title ?? item.identifier}
        </Link>
        <span className={styles.reason}>{item.reason_text ?? item.text}</span>
      </div>
      <StageLabel stage={item.stage} />
      <span className={styles.time}>{waitingText(item.waiting_since, item.expires_at, now)}</span>
      {acoes && (
        <div className={styles.actions}>
          {item.merge_approval ? (
            item.sha != null && (
              <Button variant="primary" disabled={temporalDown} onClick={() => onApproveMerge(item)}>
                Approve merge
              </Button>
            )
          ) : (
            <Button variant="primary" disabled={temporalDown} onClick={() => onAnswer(item)}>
              Answer
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
