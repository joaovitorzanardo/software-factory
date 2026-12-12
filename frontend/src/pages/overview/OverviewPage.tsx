import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { postApproveMerge } from "../../api/actions";
import { apiGet, UnauthorizedError } from "../../api/client";
import type { HealthResponse } from "../../api/types";
import { useActionRunner } from "../../api/useActionRunner";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { Alert } from "../../components/Alert";
import { ApproveMergeDialog } from "../../components/ApproveMergeDialog";
import { Button, ExternalLinkButton } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { formatCost } from "../../components/format";
import { IssueTable } from "../../components/IssueTable";
import { KpiCard } from "../../components/KpiCard";
import { executionPath } from "../../shell/pages";
import { SHELL_POLL_MS } from "../../shell/useShellData";
import { costDelta, countDelta, temporalDown, webhookNotice } from "./overview";
import styles from "./OverviewPage.module.css";
import { OverviewSkeleton } from "./OverviewSkeleton";
import { Panel } from "./Panel";
import { QuestionCard } from "./QuestionCard";
import type { NeedsYouItem, OverviewResponse } from "./types";

const README = "https://github.com/joaovitorzanardo/software-factory/blob/main/README.md";
const WEBHOOK_TITLE = "No events from Linear";
const WEBHOOK_TEXT = "No webhook received in the last 24h. Check the webhook URL and that it subscribes to Issues and Comments.";

// Centraliza um EmptyState na largura do contêiner (a área de conteúdo ou um painel).
function Centered({ children }: { children: React.ReactNode }) {
  return <div className={styles.centered}>{children}</div>;
}

export function OverviewPage() {
  const { authEpoch, unauthorized } = useAuth();
  const navigate = useNavigate();
  // /api/overview pode levar 20 s com o Temporal lento e o polling aborta a chamada anterior: 30 s, sempre ligado.
  const overview = usePolling((s) => apiGet<OverviewResponse>("/api/overview", s), SHELL_POLL_MS, [authEpoch]);
  // Os callbacks de run rodam depois do render que os criou: o ref garante o reload mais novo.
  const overviewRef = useRef(overview);
  overviewRef.current = overview;
  const health = usePolling((s) => apiGet<HealthResponse>("/api/health", s), SHELL_POLL_MS, [authEpoch]);
  const { busy, run } = useActionRunner();
  // Item cujo diálogo de merge está aberto (identifier) e perguntas já aprovadas (comment_id), escondidas até o servidor alcançar.
  const [merging, setMerging] = useState<string | null>(null);
  const [approved, setApproved] = useState<Set<string>>(new Set());
  const retry = () => {
    health.reload();
    overview.reload();
  };

  const data = overview.data;
  // Health com erro vira null, como na casca: o último valor guardado pode estar velho.
  const saude = health.error ? null : health.data;
  const down = temporalDown(saude, data);
  const aviso = webhookNotice(saude, data);
  const visiveis = (data?.needs_you ?? []).filter((i) => i.comment_id == null || !approved.has(i.comment_id));
  const emMerge = merging == null ? null : (data?.needs_you.find((i) => i.identifier === merging && i.merge_approval) ?? null);
  // Sem o item na fila, o diálogo não fica armado para reaparecer sozinho se o identifier voltar.
  useEffect(() => {
    if (merging != null && data != null && emMerge == null) setMerging(null);
  }, [merging, data, emMerge]);
  // O envio usa o sha e o comment_id que o usuário viu e confirmou; Retry reenvia esse mesmo sha.
  function aprovar(alvo: NeedsYouItem) {
    const { identifier, sha, comment_id } = alvo;
    if (sha == null) return;
    void run({
      send: () => postApproveMerge(identifier, sha),
      saved: "Merge approved",
      failed: "Couldn't approve the merge",
      onSuccess: () => {
        if (comment_id != null) setApproved((s) => new Set(s).add(comment_id));
        setMerging(null);
        overviewRef.current.reload();
      },
      // O item mudou no servidor: fecha o diálogo e exige nova confirmação com o que vier do reload.
      onConflict: () => {
        setMerging(null);
        overviewRef.current.reload();
      },
    });
  }
  const falhou = overview.error != null && !(overview.error instanceof UnauthorizedError);
  const retryButton = (
    <Button size="small" onClick={retry}>
      Retry
    </Button>
  );

  function corpo() {
    if (saude?.workspace.new) {
      return (
        <Centered>
          <EmptyState
            title="Connect your first project"
            description="Link a GitHub repo in a Linear project's Resources and add a .factory.toml with test_command."
            action={<ExternalLinkButton href={`${README}#setup`} arrow={false}>Read setup guide</ExternalLinkButton>}
          />
        </Centered>
      );
    }
    if (data == null && (falhou || unauthorized)) return null;
    // Sem dados do overview, ou sem nada do health ainda (e sem erro dele), mostra o esqueleto.
    if (data == null || (health.data == null && health.error == null)) return <OverviewSkeleton />;
    if (aviso === "empty") {
      return (
        <Centered>
          <EmptyState
            title={WEBHOOK_TITLE}
            description={WEBHOOK_TEXT}
            action={<ExternalLinkButton href={`${README}#webhook-do-linear`} arrow={false}>Check webhook</ExternalLinkButton>}
          />
        </Centered>
      );
    }
    const now = new Date();
    const abrir = (identifier: string) => navigate(executionPath(identifier));
    const ativas = data.active.length;
    const { cards } = data;
    return (
      <>
        {aviso === "alert" && (
          <Alert
            tone="attention"
            title={WEBHOOK_TITLE}
            description={WEBHOOK_TEXT}
            action={<ExternalLinkButton href={`${README}#webhook-do-linear`} size="small" arrow={false}>Check webhook</ExternalLinkButton>}
          />
        )}
        {visiveis.length > 0 && (
          <Panel
            title="Needs you"
            badge={visiveis.length}
            note={
              down
                ? "Questions the factory posted in Linear. Answering and approving need Temporal, so they are off until the connection is back."
                : "Questions the factory posted in Linear. It waits up to 7 days for a reply."
            }
            link={{ to: "/executions?state=waiting", label: `View all ${visiveis.length} →` }}
          >
            {visiveis.map((item) => (
              <QuestionCard
                key={item.comment_id ?? `${item.issue_id}:${item.waiting_since}`}
                item={item}
                now={now}
                temporalDown={down}
                onAnswer={(i) => navigate(executionPath(i.identifier), { state: { focus: "answer" } })}
                onApproveMerge={(i) => setMerging(i.identifier)}
              />
            ))}
          </Panel>
        )}
        <ApproveMergeDialog
          open={emMerge != null}
          issueRef={merging ?? ""}
          files={emMerge?.files ?? []}
          shaShort={emMerge?.sha_short ?? ""}
          busy={busy}
          onConfirm={() => emMerge != null && aprovar(emMerge)}
          onCancel={() => setMerging(null)}
        />
        <div className={styles.cards}>
          {down ? (
            <KpiCard label="Active issues" value={null} detail="Live state unavailable" />
          ) : (
            <KpiCard
              label="Active issues"
              value={cards.active_issues.current == null ? null : String(cards.active_issues.current)}
              {...countDelta(cards.active_issues.current, cards.active_issues.previous)}
            />
          )}
          <KpiCard label="Merged this week" value={String(cards.merges.current)} {...countDelta(cards.merges.current, cards.merges.previous)} />
          <KpiCard
            label="Est. cost (7d)"
            value={cards.cost.current.cost_usd == null ? null : formatCost(cards.cost.current.cost_usd)}
            {...costDelta(cards.cost.current.cost_usd, cards.cost.previous.cost_usd)}
          />
        </div>
        <Panel
          title="Active issues"
          note={down ? "—" : `${ativas} ${ativas === 1 ? "issue" : "issues"}`}
          noteTone="muted"
          link={{ to: "/executions", label: "View all issues →" }}
        >
          {down ? (
            <Centered>
              <EmptyState title="Active issues unavailable" description="Active issues are unavailable while Temporal is unreachable." />
            </Centered>
          ) : (
            <IssueTable
              rows={data.active}
              now={now}
              onOpen={abrir}
              empty={<EmptyState title="No active issues" description="Issues the factory picks up from Linear show up here." />}
            />
          )}
        </Panel>
      </>
    );
  }

  return (
    <>
      <h1 className={styles.srOnly}>Overview</h1>
      {falhou && (
        <Alert
          tone="danger"
          title="Can't load the overview"
          description="The factory API didn't respond. Retrying every 30 seconds."
          action={retryButton}
        />
      )}
      {down && (
        <Alert
          tone="danger"
          title="Can't reach Temporal"
          description="Workflows aren't starting. Webhooks will be retried by Linear."
          action={retryButton}
        />
      )}
      {corpo()}
    </>
  );
}
