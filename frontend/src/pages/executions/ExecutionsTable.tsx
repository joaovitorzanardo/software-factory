import { Fragment, type KeyboardEvent } from "react";
import { Disclosure } from "../../components/Disclosure";
import { formatCost, formatRelative, formatTokens } from "../../components/format";
import { STAGE_LABELS, type Stage } from "../../components/StageLabel";
import { StageProgress } from "../../components/StageProgress";
import { StatusLine } from "../../components/StatusLine";
import { ExpandedRow } from "./ExpandedRow";
import styles from "./ExecutionsTable.module.css";
import type { ExecutionItem } from "./types";

type ExecutionsTableProps = {
  rows: ExecutionItem[];
  now: Date;
  openId: string | null;
  onToggle: (identifier: string) => void;
  onOpenExecution: (identifier: string) => void;
  onAnswer: (identifier: string) => void;
};

const COLUNAS = ["Issue", "Progress", "Cost", "Tokens", "Updated"];
const DIREITA = new Set(["Cost", "Tokens", "Updated"]);

// Nome da etapa em texto simples; na fila mostra "Planning" (Figma 196:4929); sem etapa conhecida, traço.
function nomeDaEtapa(row: ExecutionItem): string {
  const etapa = row.stage ?? (row.state === "queued" ? "plan" : null);
  return etapa != null && Object.hasOwn(STAGE_LABELS, etapa) ? STAGE_LABELS[etapa as Stage] : "—";
}

// Tabela de execuções (Figma 196:4929 linha calma, 214:5120 linha aberta).
export function ExecutionsTable({ rows, now, openId, onToggle, onOpenExecution, onAnswer }: ExecutionsTableProps) {
  return (
    <div className={styles.wrap}>
      <table className={styles.table}>
        <colgroup>
          {/* Larguras do Figma (340, 96, 112, 100) mais os 16px de gap; a última leva também o padding-right de 20. */}
          <col />
          <col style={{ width: 356 }} />
          <col style={{ width: 112 }} />
          <col style={{ width: 128 }} />
          <col style={{ width: 136 }} />
        </colgroup>
        <thead>
          <tr className={styles.thead}>
            {COLUNAS.map((nome) => (
              <th key={nome} scope="col" className={styles.th} data-align={DIREITA.has(nome) ? "right" : undefined}>
                {nome}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const aberta = row.identifier === openId;
            const alternar = () => onToggle(row.identifier);
            // Enter/Space só valem para a própria linha: teclas vindas de botões internos não alternam.
            const aoTeclar = (e: KeyboardEvent<HTMLTableRowElement>) => {
              if (e.target !== e.currentTarget) return;
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                alternar();
              }
            };
            return (
              <Fragment key={row.identifier}>
                <tr className={styles.row} data-open={aberta} tabIndex={0} onClick={alternar} onKeyDown={aoTeclar}>
                  <td className={styles.td}>
                    <div className={styles.issue}>
                      <Disclosure open={aberta} onToggle={alternar} label={`${aberta ? "Collapse" : "Expand"} ${row.identifier}`} />
                      <span className={styles.id}>{row.identifier}</span>
                      <span className={styles.title}>{row.title}</span>
                    </div>
                  </td>
                  <td className={styles.td}>
                    <div className={styles.progress}>
                      <StageProgress steps={row.steps} state={row.state} />
                      <div className={styles.stage}>
                        <span className={styles.stageName}>{nomeDaEtapa(row)}</span>
                        <StatusLine state={row.state} />
                      </div>
                    </div>
                  </td>
                  <td className={`${styles.td} ${styles.num}`} data-align="right">
                    {formatCost(row.tokens.cost_usd)}
                  </td>
                  <td className={`${styles.td} ${styles.num}`} data-align="right">
                    {formatTokens(row.tokens.total)}
                  </td>
                  <td className={`${styles.td} ${styles.updated}`} data-align="right">
                    {formatRelative(row.updated_at, now)}
                  </td>
                </tr>
                {aberta && (
                  <tr className={styles.expandedRow}>
                    <td colSpan={5} className={styles.expandedCell}>
                      <ExpandedRow item={row} now={now} onOpenExecution={onOpenExecution} onAnswer={onAnswer} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
