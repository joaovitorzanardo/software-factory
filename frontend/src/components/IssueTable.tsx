import type { KeyboardEvent, ReactNode } from "react";
import type { IssueRowData } from "../api/types";
import { formatAttempt, formatCost, formatRelative, formatTokens } from "./format";
import styles from "./IssueTable.module.css";
import { StageLabel } from "./StageLabel";
import { StatusCell } from "./StatusPill";

type IssueTableProps = {
  rows: IssueRowData[];
  now?: Date;
  tokenStyle?: "full" | "compact";
  renderProgress?: (row: IssueRowData) => ReactNode;
  onOpen?: (identifier: string) => void;
  renderActions?: (row: IssueRowData) => ReactNode;
  empty?: ReactNode;
};

const COLUNAS = ["Issue", "Stage", "Status", "Attempt", "Cost", "Tokens", "Updated"];

// Tabela de issues (Figma 126:2291 cabeçalho, 126:2361 linha). Uma issue na fila mostra "Queued" na etapa.
export function IssueTable({ rows, now = new Date(), tokenStyle = "full", renderProgress, onOpen, renderActions, empty }: IssueTableProps) {
  return (
    <div className={styles.wrap}>
      <table className={styles.table}>
        <colgroup>
          {/* Larguras do Figma (210, 200, 64, 88, 104, 84) mais os 16px de gap; a última leva também o padding-right de 20. */}
          <col />
          <col style={{ width: 226 }} />
          <col style={{ width: 216 }} />
          <col style={{ width: 80 }} />
          <col style={{ width: 104 }} />
          <col style={{ width: 120 }} />
          <col style={{ width: 120 }} />
        </colgroup>
        <thead>
          <tr className={styles.thead}>
            {COLUNAS.map((nome) => (
              <th key={nome} scope="col" className={styles.th} data-align={nome === "Cost" || nome === "Tokens" ? "right" : undefined}>
                {nome}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const tentativa = row.attempt != null && row.attempt_limit != null ? { n: row.attempt, limit: row.attempt_limit } : null;
            const abrir = onOpen ? () => onOpen(row.identifier) : undefined;
            // Enter/Space só valem para a própria linha: teclas vindas de botões internos não abrem.
            const aoTeclar = abrir
              ? (e: KeyboardEvent<HTMLTableRowElement>) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    abrir();
                  }
                }
              : undefined;
            return (
              <tr
                key={row.identifier}
                className={styles.row}
                data-clickable={abrir ? "true" : undefined}
                tabIndex={abrir ? 0 : undefined}
                onClick={abrir}
                onKeyDown={aoTeclar}
              >
                <td className={styles.td}>
                  <div className={styles.issue}>
                    <span className={styles.id} data-testid="issue-id">
                      {row.identifier}
                    </span>
                    <span className={styles.title}>{row.title}</span>
                  </div>
                </td>
                <td className={styles.td}>
                  <div className={styles.stage}>
                    {renderProgress?.(row)}
                    <StageLabel stage={row.state === "queued" ? "queued" : row.stage} />
                  </div>
                </td>
                <td className={styles.td}>
                  <StatusCell state={row.state} attempt={tentativa} />
                </td>
                <td className={`${styles.td} ${styles.attempt}`}>{formatAttempt(row.attempt, row.attempt_limit)}</td>
                <td className={`${styles.td} ${styles.num}`} data-align="right">
                  {formatCost(row.tokens.cost_usd)}
                </td>
                <td className={`${styles.td} ${styles.num}`} data-align="right">
                  {formatTokens(row.tokens.total, tokenStyle)}
                </td>
                <td className={`${styles.td} ${styles.updated}`}>
                  <span className={styles.updatedText}>{formatRelative(row.updated_at, now)}</span>
                  {renderActions && (
                    <div className={styles.actions} onClick={(e) => e.stopPropagation()}>
                      {renderActions(row)}
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 && empty && <div className={styles.empty}>{empty}</div>}
    </div>
  );
}
