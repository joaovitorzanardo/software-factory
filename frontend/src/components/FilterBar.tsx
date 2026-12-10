import type { ReactNode } from "react";
import styles from "./FilterBar.module.css";

// Barra de filtros (Figma 197:4851): filtros à esquerda, período à direita.
export function FilterBar({ children, period }: { children: ReactNode; period: ReactNode }) {
  return (
    <div className={styles.bar}>
      {children}
      <div className={styles.period}>{period}</div>
    </div>
  );
}
