import { Link } from "react-router";
import { ExternalLinkButton } from "../../components/Button";
import { formatDuration } from "../../components/format";
import { pillState, StatusPill } from "../../components/StatusPill";
import { formatStarted } from "./detail";
import type { ExecutionHeaderData } from "./types";
import { useElapsed } from "./useExecutionDetail";
import styles from "./ExecutionHeader.module.css";

// Cabeçalho do detalhe (Figma 117:4563): voltar, identificador + título + pill, links e linha de meta.
export function ExecutionHeader({ header, backTo }: { header: ExecutionHeaderData; backTo: string }) {
  const estado = pillState(header.state);
  const comTentativa = header.attempt != null && header.attempt_limit != null;
  const decorrido = useElapsed(header.running_for_s, true);
  const { links } = header;

  const meta: string[] = [
    header.project?.name,
    header.type,
    header.started_at ? `Started ${formatStarted(header.started_at)}` : null,
    decorrido != null ? `Running for ${formatDuration(decorrido)}` : null,
    comTentativa ? `attempt ${header.attempt} of ${header.attempt_limit} (asks you in Linear after ${header.attempt_limit})` : null,
  ].filter((item): item is string => item != null && item !== "");

  return (
    <header className={styles.header}>
      <Link className={styles.back} to={backTo}>
        ← All issues
      </Link>
      <div className={styles.titleRow}>
        <div className={styles.title}>
          <span className={styles.tag}>{header.identifier}</span>
          <h1 className={styles.h1}>{header.title}</h1>
          {estado && <StatusPill state={estado} attempt={comTentativa ? { n: header.attempt!, limit: header.attempt_limit! } : null} />}
        </div>
        <div className={styles.links}>
          {links.linear && <ExternalLinkButton href={links.linear}>Open in Linear</ExternalLinkButton>}
          {header.branch &&
            (links.branch ? (
              <ExternalLinkButton href={links.branch} arrow={false}>
                {header.branch}
              </ExternalLinkButton>
            ) : (
              <span className={styles.branch}>{header.branch}</span>
            ))}
          {links.temporal && (
            <a className={styles.ghost} href={links.temporal} target="_blank" rel="noopener noreferrer">
              Open in Temporal ↗
            </a>
          )}
        </div>
      </div>
      <p className={styles.meta} data-testid="header-meta">
        {meta.join(" · ")}
      </p>
    </header>
  );
}
