import styles from "./LiveDot.module.css";

// Indicador de "ao vivo" (Figma 120:2208): 14×14, alterna On e Dim a cada 600 ms.
export function LiveDot() {
  return <span aria-hidden="true" data-testid="live-dot" className={styles.dot} />;
}
