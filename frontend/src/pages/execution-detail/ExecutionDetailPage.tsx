import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { postAnswer, postApproveMerge, postStop } from "../../api/actions";
import { useActionRunner } from "../../api/useActionRunner";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { ApproveMergeDialog } from "../../components/ApproveMergeDialog";
import { EmptyState } from "../../components/EmptyState";
import { StopDialog } from "../../components/StopDialog";
import { Stepper } from "../../components/Stepper";
import { ActionBar } from "./ActionBar";
import { AnswerPanel } from "./AnswerPanel";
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

// A rota reaproveita o componente ao trocar de issue; a key zera o estado por issue
// (diálogo, respondidas, stopSent) e descarta efeitos de requisições em voo.
export function ExecutionDetailPage() {
  const { ref = "" } = useParams();
  return <ExecutionDetail key={ref} ref_={ref} />;
}

function ExecutionDetail({ ref_: ref }: { ref_: string }) {
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const { data, notFound, failed, reload } = useExecutionDetail(ref);
  const runner = useActionRunner();
  const [dialog, setDialog] = useState<"stop" | "merge" | null>(null);
  // comment_ids já respondidos/aprovados: o bloco continua escondido até o webhook trocar a pergunta.
  const [answered, setAnswered] = useState<ReadonlySet<string>>(new Set());
  const [stopSent, setStopSent] = useState(false);
  // Intenção de foco lida uma vez: o state persiste entre polls e não deve refocar uma pergunta nova.
  const [focarResposta, setFocarResposta] = useState(() => (location.state as { focus?: unknown } | null)?.focus === "answer");
  const campoRef = useRef<HTMLTextAreaElement>(null);
  const estado = data?.header.state ?? null;
  const painelMontado = data?.header.state === "waiting" && data.header.question?.answerable === true;
  useEffect(() => {
    if (painelMontado) setFocarResposta(false);
  }, [painelMontado]);
  useEffect(() => {
    if (estado !== "running" && estado !== "waiting") setStopSent(false);
  }, [estado]);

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

  const q = data.header.question;
  const hideQuestion = q?.comment_id != null && answered.has(q.comment_id);
  const waiting = data.header.state === "waiting";
  const showAnswer = waiting && q != null && q.answerable && !q.merge_approval && !hideQuestion;
  const marcar = (id: string | null) => {
    if (id != null) setAnswered((prev) => new Set(prev).add(id));
  };
  const concluir = () => {
    setDialog(null);
    reload();
  };
  const stop = () =>
    runner.run({
      send: () => postStop(ref),
      saved: "Stopped · resumes from To Do",
      failed: `Couldn't stop ${ref}`,
      onSuccess: () => {
        setStopSent(true);
        concluir();
      },
      onConflict: reload,
    });
  const aprovar = () => {
    if (q?.sha == null) return Promise.resolve(false);
    const { sha, comment_id } = q;
    return runner.run({
      send: () => postApproveMerge(ref, sha),
      saved: "Merge approved",
      failed: "Couldn't approve the merge",
      onSuccess: () => {
        marcar(comment_id);
        concluir();
      },
      // O sha pode ter mudado: fecha o diálogo e exige nova confirmação com o que vier do reload.
      onConflict: concluir,
    });
  };
  const responder = (text: string) => {
    const comment_id = q?.comment_id ?? null;
    return runner.run({
      send: () => postAnswer(ref, text),
      saved: "Answer posted",
      failed: "Couldn't post the answer",
      onSuccess: () => {
        marcar(comment_id);
        reload();
      },
      onConflict: reload,
    });
  };
  const fecharDialogo = () => {
    if (!runner.busy) setDialog(null);
  };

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
      <ActionBar
        header={data.header}
        onStop={stopSent ? undefined : () => setDialog("stop")}
        stopDisabled={!data.temporal_available}
        onAnswer={() => campoRef.current?.focus()}
        onApproveMerge={() => setDialog("merge")}
        hideQuestion={hideQuestion}
      />
      {showAnswer && (
        <AnswerPanel
          key={q.comment_id ?? ref}
          question={q}
          now={new Date()}
          busy={runner.busy}
          autoFocus={focarResposta}
          onSubmit={responder}
          textareaRef={campoRef}
        />
      )}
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
      <StopDialog open={dialog === "stop"} issueRef={ref} busy={runner.busy} onConfirm={stop} onCancel={fecharDialogo} />
      <ApproveMergeDialog
        open={dialog === "merge"}
        issueRef={ref}
        files={q?.files ?? []}
        shaShort={q?.sha_short ?? ""}
        busy={runner.busy}
        onConfirm={aprovar}
        onCancel={fecharDialogo}
      />
    </div>
  );
}
