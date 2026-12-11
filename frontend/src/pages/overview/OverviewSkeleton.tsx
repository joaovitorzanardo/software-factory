import styles from "./OverviewSkeleton.module.css";

// Esqueleto com a forma das seções: painel de perguntas, três cards e a tabela.
export function OverviewSkeleton() {
  return (
    <div className={styles.skeleton} role="status" aria-label="Loading overview">
      <div className={`${styles.block} ${styles.panel}`} />
      <div className={styles.cards}>
        <div className={`${styles.block} ${styles.card}`} />
        <div className={`${styles.block} ${styles.card}`} />
        <div className={`${styles.block} ${styles.card}`} />
      </div>
      <div className={`${styles.block} ${styles.table}`} />
    </div>
  );
}
