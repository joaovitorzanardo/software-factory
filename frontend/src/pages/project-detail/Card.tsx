import type { ReactNode } from "react";
import styles from "./Card.module.css";

// Superfície dos painéis do corpo (Figma 117:5250, 117:5262, 117:5277): título, subtítulo e ação opcional à direita.
export function Card({
  title,
  subtitle,
  action,
  children,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className={styles.card}>
      <header className={styles.cabecalho}>
        <div className={styles.titulos}>
          <h2 className={styles.titulo}>{title}</h2>
          {subtitle ? <p className={styles.subtitulo}>{subtitle}</p> : null}
        </div>
        {action}
      </header>
      {children}
    </section>
  );
}
