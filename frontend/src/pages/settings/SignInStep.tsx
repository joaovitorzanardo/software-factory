import type { ReactNode } from "react";
import styles from "./SignInStep.module.css";

type SignInStepProps = {
  number: number;
  done: boolean;
  title: string;
  children: ReactNode;
};

// Passo do login (Figma 117:2073): círculo numerado (ou ✓) e conteúdo alinhado ao título.
export function SignInStep({ number, done, title, children }: SignInStepProps) {
  return (
    <div className={styles.step}>
      <span className={styles.circle} aria-hidden="true">
        {done ? "✓" : number}
      </span>
      <div className={styles.body}>
        <h3 className={styles.title}>
          {title}
          {done && <span className={styles.visuallyHidden}> (done)</span>}
        </h3>
        {children}
      </div>
    </div>
  );
}
