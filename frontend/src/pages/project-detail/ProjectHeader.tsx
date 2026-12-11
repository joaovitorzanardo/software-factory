import { Link } from "react-router";
import { ExternalLinkButton } from "../../components/Button";
import { PAGES } from "../../shell/pages";
import { headerMeta } from "./format";
import styles from "./ProjectHeader.module.css";
import type { ProjectHeader } from "./types";

// Cabeçalho do Project detail (Figma 117:5211).
export function ProjectHeaderView({ header }: { header: ProjectHeader }) {
  const meta = headerMeta(header);
  return (
    <header className={styles.cabecalho}>
      <Link className={styles.voltar} to={PAGES.projects.path}>
        ← All projects
      </Link>
      <div className={styles.titulo}>
        {header.prefix && <span className={styles.chave}>{header.prefix}</span>}
        <h1 className={styles.nome}>{header.name}</h1>
        {header.running != null && header.running > 0 && <span className={styles.badge}>{header.running} running</span>}
        <span className={styles.espaco} />
        {header.url && <ExternalLinkButton href={header.url}>Open in Linear</ExternalLinkButton>}
        {header.repo && header.repo_url && (
          <ExternalLinkButton href={header.repo_url}>{`${header.repo} on GitHub`}</ExternalLinkButton>
        )}
      </div>
      {meta.length > 0 && (
        <p className={styles.meta}>
          {meta.map((item, i) => (
            <span key={item} className={styles.item}>
              {i > 0 && <span aria-hidden="true">·</span>}
              {item}
            </span>
          ))}
        </p>
      )}
    </header>
  );
}
