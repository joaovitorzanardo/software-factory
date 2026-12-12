import { useId, type ReactNode, type Ref, type RefObject } from "react";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import styles from "./SignInDialog.module.css";

type SignInDialogProps = {
  logo: string;
  title: string;
  description: string;
  /** Ausente = sem "×". */
  onClose?: () => void;
  onEscape: () => void;
  footer: ReactNode;
  /** Repassado ao Dialog: quem usa escolhe o foco inicial. */
  initialFocus?: RefObject<HTMLElement | null>;
  children: ReactNode;
};

// Casca do diálogo de login (Figma Dialog/Header 267:4228 + Dialog/Footer 267:4237).
export function SignInDialog({ logo, title, description, onClose, onEscape, footer, initialFocus, children }: SignInDialogProps) {
  const titleId = useId();
  const descId = useId();
  return (
    <Dialog open onClose={onEscape} width={560} labelledBy={titleId} describedBy={descId} initialFocus={initialFocus} footer={footer}>
      <div className={styles.header}>
        <span className={styles.logo}>
          <img src={logo} alt="" width={24} height={24} />
        </span>
        <h2 id={titleId} className={styles.title}>
          {title}
        </h2>
        {onClose && (
          <Button className={styles.close} aria-label="Close" onClick={onClose}>
            ×
          </Button>
        )}
      </div>
      <p id={descId} className={styles.description}>
        {description}
      </p>
      {children}
    </Dialog>
  );
}

export function Spinner() {
  return <span className={styles.spinner} aria-hidden="true" />;
}

// Corpo do estado conectado (círculo verde com ✓, título e linha da conta).
export function SignInConnected({ title, line }: { title: string; line: string }) {
  return (
    <div className={styles.connected}>
      <span className={styles.check} aria-hidden="true">
        ✓
      </span>
      <div className={styles.connectedText}>
        <p className={styles.connectedTitle}>{title}</p>
        <p className={styles.connectedLine}>{line}</p>
      </div>
    </div>
  );
}

// "Done" verde do estado conectado.
export function DoneButton({ onClick, ref }: { onClick: () => void; ref?: Ref<HTMLButtonElement> }) {
  return (
    <Button ref={ref} className={styles.done} onClick={onClick}>
      Done
    </Button>
  );
}
