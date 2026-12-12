import { Button } from "../../components/Button";
import type { ExecutionHeaderData } from "./types";
import styles from "./ActionBar.module.css";

type Props = {
  header: ExecutionHeaderData;
  onStop?: () => void;
  onAnswer?: () => void;
  onApproveMerge?: () => void;
  stopDisabled?: boolean;
  hideQuestion?: boolean; // pergunta já respondida/aprovada, à espera do webhook
};

function LinkExterno({ href, children }: { href: string; children: string }) {
  return (
    <a className={styles.link} href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

// Ações por estado (Figma 122:2334, 141:2946: Stop antes de Answer/Approve merge). Botão sem handler não aparece; View diff e View PR são links.
export function ActionBar({ header, onStop, onAnswer, onApproveMerge, stopDisabled, hideQuestion }: Props) {
  const { state, links } = header;
  const running = state === "running";
  const waiting = state === "waiting";
  const diff = running ? (links.pr ? `${links.pr}/files` : links.compare) : null;
  const q = header.question;
  const pergunta = waiting && !hideQuestion && q?.answerable === true;
  const itens = [
    (running || waiting) && onStop && (
      <Button key="stop" variant="danger" disabled={stopDisabled} onClick={onStop}>
        Stop
      </Button>
    ),
    pergunta && q.merge_approval && q.sha && onApproveMerge && (
      <Button key="merge" variant="primary" onClick={onApproveMerge}>
        Approve merge
      </Button>
    ),
    pergunta && !q.merge_approval && onAnswer && (
      <Button key="answer" variant="primary" onClick={onAnswer}>
        Answer
      </Button>
    ),
    diff && (
      <LinkExterno key="diff" href={diff}>
        View diff
      </LinkExterno>
    ),
    !running && !waiting && links.pr && (
      <LinkExterno key="pr" href={links.pr}>
        View PR ↗
      </LinkExterno>
    ),
  ].filter(Boolean);
  if (itens.length === 0) return null;
  return <div className={styles.bar}>{itens}</div>;
}
