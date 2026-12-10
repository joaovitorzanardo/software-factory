import styles from "./AppLayout.module.css";

// Página provisória: só o título, até cada tela ganhar conteúdo.
export function EmptyPage({ title }: { title: string }) {
  return <h1 className={styles.title}>{title}</h1>;
}
