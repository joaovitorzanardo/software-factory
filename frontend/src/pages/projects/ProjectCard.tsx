import { Link } from "react-router";
import { formatCost, formatRelative } from "../../components/format";
import { StatusCell } from "../../components/StatusPill";
import type { PeriodValue } from "../../components/useFilterParams";
import { PAGES, executionPath } from "../../shell/pages";
import { failureDetail, tokensLabel } from "./format";
import { Sparkline } from "./Sparkline";
import styles from "./ProjectCard.module.css";
import type { ProjectCardData } from "./types";

const TRACO = "—";

// Card de projeto (Figma 117:606). O card inteiro é clicável pelo ::after do link "Open project →".
export function ProjectCard({ project, period, now }: { project: ProjectCardData; period: PeriodValue; now: Date }) {
  const { name, prefix, description, failures, last_activity: atividade } = project;
  return (
    <article className={styles.card}>
      <header className={styles.topo}>
        <div className={styles.titulo}>
          <h3 className={styles.nome}>{name}</h3>
          {prefix && <span className={styles.chave}>{prefix}</span>}
        </div>
        {project.needs_you && <span className={styles.atencao}>Needs you</span>}
        <Link className={styles.abrir} to={`${PAGES.projects.path}/${encodeURIComponent(project.id)}`} aria-label={`Open project → ${name}`}>
          Open project →
        </Link>
      </header>
      <p className={styles.descricao}>{description}</p>

      <div className={styles.metricas}>
        <div className={styles.metrica}>
          <span className={styles.rotulo}>Token usage</span>
          <span className={styles.valor}>{tokensLabel(project.tokens.total)}</span>
          <span className={styles.custo}>
            <Sparkline series={project.cost_series} />
            <span className={styles.detalhe}>
              <strong className={styles.custoValor}>{formatCost(project.cost_7d_usd)}</strong> · 7-day cost
            </span>
          </span>
        </div>
        <div className={styles.metrica}>
          <span className={styles.rotulo}>Total runs</span>
          <span className={styles.valor}>{project.executions.total}</span>
          <span className={styles.detalhe}>{project.executions.completed} completed</span>
        </div>
        <div className={styles.metrica}>
          <span className={styles.rotulo}>Failed runs</span>
          <span className={styles.valor}>{failures?.count ?? TRACO}</span>
          <span className={styles.detalhe} data-trend={failures?.trend === "up" ? "up" : undefined}>
            {failureDetail(failures, period)}
          </span>
        </div>
        <div className={styles.metrica}>
          <span className={styles.rotulo}>Running now</span>
          <span className={styles.valor}>{project.running ?? TRACO}</span>
          <span className={styles.detalhe}>{project.queued == null ? TRACO : `${project.queued} queued`}</span>
        </div>
      </div>

      <footer className={styles.rodape}>
        <span className={styles.rotuloAtividade}>Latest activity</span>
        {atividade ? (
          <>
            <Link className={styles.atividade} to={executionPath(atividade.identifier)}>
              {atividade.identifier} · {atividade.title}
            </Link>
            <span className={styles.estado}>
              <StatusCell state={atividade.state} />
              <span className={styles.tempo}>{formatRelative(atividade.at, now)}</span>
            </span>
          </>
        ) : (
          <span className={styles.semAtividade}>No activity yet</span>
        )}
      </footer>
    </article>
  );
}
