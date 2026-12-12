import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Stepper } from "../../components/Stepper";
import { ActionBar } from "./ActionBar";
import { DetailCards } from "./DetailCards";
import { flattenSessions, isLive, resolveSelection } from "./detail";
import { ExecutionHeader } from "./ExecutionHeader";
import styles from "./ExecutionDetailPage.module.css";
import { RunsTree } from "./RunsTree";
import { SessionHeader } from "./SessionHeader";
import { SessionLog } from "./SessionLog";
import { IDLE_POLL_MS, LIVE_POLL_MS, useExecutionDetail, useSessionDetail } from "./useExecutionDetail";

// Esqueleto com a forma da tela: cabeçalho, cinco cards, stepper e a grade.
function Skeleton({ issueRef }: { issueRef: string }) {
  const b = styles.block;
  return (
    <div className={styles.page} aria-busy="true" role="status" aria-label="Loading execution">
      <h1 className={styles.srOnly}>{issueRef}</h1>
      <div className={`${b} ${styles.skHeader}`} />
      <div className={styles.skCards}>
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className={`${b} ${styles.skCard}`} />
        ))}
      </div>
      <div className={`${b} ${styles.skStepper}`} />
      <div className={styles.skGrid}>
        <div className={`${b} ${styles.skTree}`} />
        <div className={`${b} ${styles.skPanel}`} />
      </div>
    </div>
  );
}

export function ExecutionDetailPage() {
  const { ref = "" } = useParams();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const { data, notFound, failed, reload } = useExecutionDetail(ref);

  const from = (location.state as { from?: unknown } | null)?.from;
  const backTo = typeof from === "string" && from.startsWith("/executions") ? from : "/executions";

  const selected = data ? resolveSelection(data.runs, params.get("session")) : null;
  const live = data != null && isLive(data);
  const sessionDetail = useSessionDetail(selected, live ? LIVE_POLL_MS : IDLE_POLL_MS);

  if (notFound) {
    return (
      <div className={styles.centered}>
        <EmptyState
          title="Issue not found"
          description={`No issue matches ${ref}.`}
          action={<Link to="/executions">View all executions</Link>}
        />
      </div>
    );
  }

  const falha = failed && (
    <Alert
      tone="danger"
      title="Couldn't load this execution"
      description="The factory API didn't respond."
      action={
        <Button size="small" onClick={reload}>
          Retry
        </Button>
      }
    />
  );

  if (data == null) {
    return (
      <div className={styles.page}>
        {falha}
        {!failed && <Skeleton issueRef={ref} />}
      </div>
    );
  }

  const entry = selected == null ? null : (flattenSessions(data.runs).find((f) => f.session.key === selected) ?? null);
  const onSelect = (key: string) => {
    const next = new URLSearchParams(params);
    next.set("session", key);
    setParams(next, { state: location.state });
  };

  return (
    <div className={styles.page}>
      {falha}
      {!data.temporal_available && (
        <Alert tone="attention" title="Temporal is unreachable" description="State and stages may be out of date." />
      )}
      <ExecutionHeader header={data.header} backTo={backTo} />
      <ActionBar header={data.header} />
      <DetailCards data={data} selectedKey={selected} />
      <Stepper issue={data.header} />
      <div className={styles.grid}>
        <RunsTree steps={data.header.steps} runs={data.runs} selectedKey={selected} onSelect={onSelect} />
        {entry && (
          <section className={styles.sessionPanel} aria-label="Session">
            <SessionHeader entry={entry} detail={sessionDetail} />
            <SessionLog
              key={entry.session.key}
              sessionKey={entry.session.key}
              hasLog={entry.session.has_log}
              durationS={(sessionDetail?.key === entry.session.key ? sessionDetail.duration_s : null) ?? entry.session.duration_s}
            />
          </section>
        )}
      </div>
    </div>
  );
}
