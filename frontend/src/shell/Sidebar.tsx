import type { ReactNode } from "react";
import { NavLink } from "react-router";
import type { HeaderResponse, HealthResponse } from "../api/types";
import { PAGES, type PageKey } from "./pages";
import styles from "./Sidebar.module.css";

type Props = { header: HeaderResponse | null; health: HealthResponse | null };

const ICONES: Record<PageKey, string> = {
  overview: styles.iconGrid,
  executions: styles.iconPlay,
  projects: styles.iconLayers,
  usage: styles.iconChart,
  settings: styles.iconGear,
};

function classeItem({ isActive }: { isActive: boolean }): string {
  return isActive ? `${styles.item} ${styles.active}` : styles.item;
}

function ItemNav({ page, children }: { page: PageKey; children?: ReactNode }) {
  const { path, label } = PAGES[page];
  return (
    // `end` só no Overview: "/" não pode ficar ativo nas outras rotas.
    <NavLink to={path} end={page === "overview"} className={classeItem}>
      <span className={`${styles.icon} ${ICONES[page]}`} aria-hidden="true" />
      <span className={styles.label}>{label}</span>
      {children}
    </NavLink>
  );
}

// Ponto de conexão: só olha o Temporal; sem /api/health o estado é desconhecido.
function ponto(health: HealthResponse | null): { title: string; className: string } {
  if (!health) return { title: "Status unknown", className: styles.dotPending };
  if (health.temporal === "ok") return { title: "Connected", className: styles.dotSuccess };
  return { title: "Temporal unreachable", className: styles.dotDanger };
}

export function Sidebar({ header, health }: Props) {
  const pendentes = header?.needs_you_count ?? 0;
  const linearUrl = header?.linear_url ?? null;
  const status = ponto(health);
  return (
    <nav className={styles.sidebar} aria-label="Main">
      <div className={styles.brand}>factory</div>
      {/* Seletor de workspace só visual por enquanto. */}
      <div className={styles.workspace}>
        <div className={styles.workspaceText}>
          <span className={styles.workspaceName}>Factory</span>
          <span className={styles.workspaceHint}>All projects · Linear</span>
        </div>
        <span className={`${styles.icon} ${styles.iconChevron}`} aria-hidden="true" />
      </div>
      <div className={styles.spacer16} />
      <ItemNav page="overview" />
      <ItemNav page="executions">
        {pendentes > 0 && (
          <span className={styles.badge} role="img" aria-label={`${pendentes} questions need you`}>
            {pendentes}
          </span>
        )}
      </ItemNav>
      <ItemNav page="projects" />
      <ItemNav page="usage" />
      <div className={styles.spacer20} />
      <div className={styles.section}>Integrations</div>
      {linearUrl && (
        <a className={styles.item} href={linearUrl} target="_blank" rel="noreferrer">
          <span className={`${styles.icon} ${styles.iconLink}`} aria-hidden="true" />
          <span className={`${styles.label} ${styles.grow}`}>Linear</span>{" "}
          <span className={styles.external}>↗</span>
        </a>
      )}
      <div className={styles.flex} />
      <ItemNav page="settings" />
      <div className={styles.status}>
        <span className={styles.statusLabel}>Factory workspace</span>
        <span className={`${styles.dot} ${status.className}`} role="img" aria-label={status.title} title={status.title} />
      </div>
    </nav>
  );
}
