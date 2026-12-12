import { useState } from "react";
import type { Ref } from "react";
import type { QuestionData } from "../../api/types";
import { Button } from "../../components/Button";
import { waitingText } from "../../components/format";
import styles from "./AnswerPanel.module.css";

// Bloco "Pending question" do detalhe (Figma 141:3279). O texto é estado interno,
// então um re-render com um `question` novo de mesmo conteúdo (polling) não o apaga.
export function AnswerPanel({ question, now, busy, autoFocus, onSubmit, textareaRef }: {
  question: QuestionData;
  now: Date;
  busy: boolean;
  autoFocus?: boolean;
  onSubmit: (text: string) => Promise<boolean>;
  textareaRef?: Ref<HTMLTextAreaElement>;
}) {
  const [text, setText] = useState("");
  const vazio = text.trim() === "";

  async function enviar() {
    if (vazio || busy) return;
    if (await onSubmit(text.trim())) setText("");
  }

  return (
    <section aria-label="Answer" className={styles.panel}>
      <p className={styles.question}>{question.text}</p>
      <p className={styles.meta}>{waitingText(question.created_at, question.expires_at, now)}</p>
      <textarea
        ref={textareaRef}
        aria-label="Answer"
        className={styles.field}
        placeholder="Write your answer…"
        maxLength={10000}
        autoFocus={autoFocus}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <Button variant="primary" busy={busy} disabled={vazio} onClick={enviar}>Answer</Button>
      <p className={styles.meta}>Your answer is posted as a reply in the Linear thread.</p>
    </section>
  );
}
