import { Link, useNavigate } from "react-router";
import { formatCost } from "../../components/format";
import { executionPath, PAGES } from "../../shell/pages";
import { StackedBar, stageSegments } from "./StackedBar";
import { formatMultiple, validCost } from "./usageFormat";
import type { UsageIssue, UsageIssuesResponse } from "./types";
import styles from "./IssueCostTable.module.css";

const COLUNAS = ["Issue", "Cost by stage", "Cost", "Sessions", "Rounds", "Fixes", "Questions", "What drove the cost"];
const NUMERICAS = new Set([2, 3, 4, 5, 6]);

function Linha({ issue, escala }: { issue: UsageIssue; escala: number }) {
  const navigate = useNavigate();
  const destino = executionPath(issue.identifier);
  return (
    <tr className={styles.row} onClick={() => navigate(destino)}>
      <td className={styles.cell}>
        <Link to={destino} className={styles.link} onClick={(e) => e.stopPropagation()}>
          <span className={styles.id}>{issue.identifier}</span>
          {issue.title && <span className={styles.title}>{issue.title}</span>}
        </Link>
      </td>
      <td className={styles.cell}>
        <div className={styles.track}>
          <StackedBar label={issue.identifier} segments={stageSegments(issue.stages)} size="issue" scale={escala} />
        </div>
      </td>
      <td className={`${styles.cell} ${styles.num}`} data-outlier={issue.outlier}>
        <span className={styles.cost}>{formatCost(issue.cost.cost_usd)}</span>
        {issue.outlier && issue.median_multiple != null && Number.isFinite(issue.median_multiple) && (
          <span className={styles.multiple}>{formatMultiple(issue.median_multiple)} median</span>
        )}
      </td>
      <td className={`${styles.cell} ${styles.num}`}>{issue.sessions}</td>
      <td className={`${styles.cell} ${styles.num}`}>{issue.rounds}</td>
      <td className={`${styles.cell} ${styles.num}`}>{issue.fixes}</td>
      <td className={`${styles.cell} ${styles.num}`}>{issue.questions}</td>
      <td className={`${styles.cell} ${styles.drivers}`}>{issue.drivers.join("; ")}</td>
    </tr>
  );
}

export function IssueCostTable({ data, periodLabel }: { data: UsageIssuesResponse; periodLabel: string }) {
  const maior = Math.max(0, ...data.items.map((i) => (validCost(i.cost.cost_usd) ? i.cost.cost_usd : 0)));
  return (
    <section className={styles.panel} aria-label="Issues by cost">
      <header className={styles.header}>
        <div className={styles.heading}>
          <h2 className={styles.titleText}>Issues by cost</h2>
          <p className={styles.subtitle}>{`${data.items.length} of ${data.total} · ${periodLabel}`}</p>
        </div>
        <Link to={PAGES.executions.path} className={styles.viewAll}>
          View all issues →
        </Link>
      </header>
      {/* O overflow-x também corta na vertical: o cabeçalho da tabela dá folga ao tooltip da 1ª linha. */}
      <div className={styles.scroll}>
        <table className={styles.table}>
          <colgroup>
            <col style={{ width: 260 }} />
            <col style={{ width: 140 }} />
            <col style={{ width: 104 }} />
            <col style={{ width: 64 }} />
            <col style={{ width: 60 }} />
            <col style={{ width: 48 }} />
            <col style={{ width: 72 }} />
            <col />
          </colgroup>
          <thead>
            <tr>
              {COLUNAS.map((c, i) => (
                <th key={c} scope="col" className={`${styles.th} ${NUMERICAS.has(i) ? styles.thNum : ""}`}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.items.map((issue) => (
              <Linha
                key={issue.issue_id}
                issue={issue}
                escala={validCost(issue.cost.cost_usd) && maior > 0 ? issue.cost.cost_usd / maior : 0}
              />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
