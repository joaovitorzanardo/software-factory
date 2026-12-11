import type { ReactNode } from "react";
import type { BarTone } from "./StackedBar";
import styles from "./Panel.module.css";

export type LegendItem = { tone: BarTone; label: string };

export const STAGE_LEGEND: LegendItem[] = [
  { tone: "plan", label: "Planning" },
  { tone: "implement", label: "Implementation" },
  { tone: "review", label: "Review" },
];

export function Legend({ items }: { items: LegendItem[] }) {
  return (
    <ul className={styles.legend}>
      {items.map((i) => (
        <li key={i.tone} className={styles.legendItem}>
          <span className={styles.swatch} data-tone={i.tone} />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

type PanelProps = { title: string; subtitle: string; legend?: ReactNode; legendAside?: boolean; note?: string | null; children: ReactNode };

// Painel da tela Usage: título, subtítulo, legenda opcional (abaixo ou à direita do título), corpo e nota.
export function Panel({ title, subtitle, legend, legendAside = false, note, children }: PanelProps) {
  return (
    <section className={styles.panel} aria-label={title}>
      <header className={styles.header}>
        <div className={styles.heading}>
          <h2 className={styles.title}>{title}</h2>
          <p className={styles.subtitle}>{subtitle}</p>
        </div>
        {legendAside && legend}
      </header>
      {!legendAside && legend}
      {children}
      {note && <p className={styles.note}>{note}</p>}
    </section>
  );
}
