import type { ReactNode } from "react";
import styles from "./KpiCard.module.css";

type KpiCardProps = {
  variant?: "metric" | "total" | "stat";
  label: string;
  value: string | null;
  detail?: string;
  trend?: "up" | "down";
  children?: ReactNode;
};

const SETAS = { up: "↑", down: "↓" } as const;

// Card de KPI (Figma 172:4189, 237:5336, 117:4275, 117:5229). O delta chega pronto da tela.
export function KpiCard({ variant = "metric", label, value, detail, trend, children }: KpiCardProps) {
  return (
    <div className={styles.card} data-variant={variant}>
      <span className={styles.label}>{label}</span>
      <span className={styles.value}>{value ?? "—"}</span>
      {children}
      {detail != null && <span className={styles.detail}>{trend ? `${SETAS[trend]} ${detail}` : detail}</span>}
    </div>
  );
}
