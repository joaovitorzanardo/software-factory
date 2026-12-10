import type { ReactNode } from "react";
import type { IssueExpandedData } from "../api/types";
import { semExecucao } from "./pipeline";
import { pillState } from "./StatusPill";
import styles from "./MetaLine.module.css";

type Issue = Pick<IssueExpandedData, "state" | "branch" | "last_test" | "pr" | "links">;

const STATUS_DO_TESTE: Record<string, string> = { running: "running", timeout: "timed out", interrupted: "interrupted" };

function Externo({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a className={styles.link} href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

function UltimoTeste({ issue }: { issue: Issue }) {
  const teste = issue.last_test;
  if (teste == null) return <>{semExecucao(issue.state) ? "not run" : "not run yet"}</>;
  if (teste.status !== "failed") return <>{STATUS_DO_TESTE[teste.status] ?? teste.status}</>;
  const primeira = teste.failure_summary?.split("\n")[0];
  if (primeira) {
    return (
      <span className={styles.summary} title={teste.failure_summary ?? undefined}>
        {primeira}
      </span>
    );
  }
  return <>{teste.failing_count ? `${teste.failing_count} failing` : "failed"}</>;
}

function PullRequest({ issue }: { issue: Issue }) {
  const pr = issue.pr;
  if (pr == null) return <>Not opened</>;
  const texto = [pr.number != null ? `#${pr.number}` : null, pr.state].filter(Boolean).join(" ") || "opened";
  const url = issue.links.pr ?? pr.url;
  return url ? <Externo href={url}>{`${texto} ↗`}</Externo> : <>{texto}</>;
}

// Linha de metadados do detalhe (Figma 214:5177). Na fila só mostra branch e Linear; merged sem branch ou PR (entregue por fora) omite o item.
export function MetaLine({ issue }: { issue: Issue }) {
  const fila = pillState(issue.state) === "queued";
  const entregue = issue.state === "merged";
  const item = (rotulo: string, valor: ReactNode) => (
    <div className={styles.pair} key={rotulo}>
      <dt className={styles.term}>{rotulo}</dt>
      <dd className={styles.value}>{valor}</dd>
    </div>
  );
  return (
    <dl className={styles.meta}>
      {(!entregue || issue.branch) && item("Branch", issue.branch ? <span className={styles.mono}>{issue.branch}</span> : "not created yet")}
      {!fila && item("Last test", <UltimoTeste issue={issue} />)}
      {!fila && (!entregue || issue.pr) && item("Pull request", <PullRequest issue={issue} />)}
      {issue.links.linear && item("Linear", <Externo href={issue.links.linear}>Open in Linear ↗</Externo>)}
    </dl>
  );
}
