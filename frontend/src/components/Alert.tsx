import type { ReactNode } from "react";
import styles from "./Alert.module.css";

export type AlertTone = "info" | "success" | "attention" | "danger";

type AlertProps = { tone: AlertTone; title: string; description?: string; action?: ReactNode };

// Alerta inline (Figma 278:4381). Danger/attention interrompem o leitor de tela; info/success são avisos educados.
export function Alert({ tone, title, description, action }: AlertProps) {
  return (
    <div className={styles.alert} role={tone === "danger" || tone === "attention" ? "alert" : "status"} data-tone={tone}>
      <span className={styles.iconBox} aria-hidden="true">
        <span className={styles.dot} />
      </span>
      <div className={styles.content}>
        <p className={styles.title}>{title}</p>
        {description && <p className={styles.description}>{description}</p>}
      </div>
      {action && <div className={styles.action}>{action}</div>}
    </div>
  );
}
