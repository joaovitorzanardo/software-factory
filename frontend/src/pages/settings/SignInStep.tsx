import type { ReactNode } from "react";
import styles from "./SignInStep.module.css";

type SignInStepProps = {
  number: number;
  done: boolean;
  title: string;
  /** Círculo em color/status/success (Figma do Claude); ausente = neutro, como no Codex. */
  highlight?: boolean;
  /** Vai ao lado do título (ex.: "Edit"). */
  action?: ReactNode;
  children: ReactNode;
};

// Passo do login (Figma 117:2073): círculo numerado (ou ✓) e conteúdo alinhado ao título.
export function SignInStep({ number, done, title, highlight, action, children }: SignInStepProps) {
  return (
    <div className={styles.step}>
      <span className={styles.circle} aria-hidden="true" data-highlight={highlight ? "true" : undefined}>
        {done ? "✓" : number}
      </span>
      <div className={styles.body}>
        <div className={styles.titleRow}>
          <h3 className={styles.title}>
            {title}
            {done && <span className={styles.visuallyHidden}> (done)</span>}
          </h3>
          {action}
        </div>
        {children}
      </div>
    </div>
  );
}
