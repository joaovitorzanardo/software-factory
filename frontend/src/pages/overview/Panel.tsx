import type { ReactNode } from "react";
import { Link } from "react-router";
import styles from "./Panel.module.css";

type Props = {
  title: string;
  badge?: number;
  note: string;
  noteTone?: "secondary" | "muted";
  link: { to: string; label: string };
  children: ReactNode;
};

// Seção da Overview: superfície com título, contagem opcional, nota e link à direita.
export function Panel({ title, badge, note, noteTone = "secondary", link, children }: Props) {
  return (
    <section className={styles.panel}>
      <header className={styles.header}>
        <h2 className={styles.title}>{title}</h2>
        {badge != null && <span className={styles.badge}>{badge}</span>}
        <span className={styles.note} data-tone={noteTone}>
          {note}
        </span>
        <Link className={styles.link} to={link.to}>
          {link.label}
        </Link>
      </header>
      {children}
    </section>
  );
}
