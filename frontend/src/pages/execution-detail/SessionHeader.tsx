import { formatCost, formatDuration } from "../../components/format";
import { formatElapsed, LiveTimer } from "../../components/LiveTimer";
import { STAGE_LABELS } from "../../components/StageLabel";
import { formatClock, formatShare, providerName, tokensLine } from "./detail";
import type { FlatSession } from "./detail";
import { ProviderLabel } from "./ProviderLabel";
import styles from "./SessionHeader.module.css";
import type { SessionDetail, TreeSession } from "./types";
import { useElapsed } from "./useExecutionDetail";

const TRACO = "—";

type Tag = { texto: string; tom: "success" | "danger" | "attention" | "neutral" };

function tagDoStatus(status: string | null): Tag | null {
  switch (status) {
    case null:
    case "running":
      return null;
    case "completed":
      return { texto: "Completed", tom: "success" };
    case "passed":
      return { texto: "Passed", tom: "success" };
    case "failed":
      return { texto: "Failed", tom: "danger" };
    case "stale":
      return { texto: "No recent output", tom: "attention" };
    case "timeout":
      return { texto: "Timed out", tom: "neutral" };
    case "interrupted":
      return { texto: "Interrupted", tom: "neutral" };
    default:
      return { texto: status.charAt(0).toUpperCase() + status.slice(1), tom: "neutral" };
  }
}

function Campo({ rotulo, children, title }: { rotulo: string; children: React.ReactNode; title?: string }) {
  return (
    <div className={styles.field}>
      <span className={styles.label}>{rotulo}</span>
      <span className={styles.value} title={title}>
        {children}
      </span>
    </div>
  );
}

function resultadoDoTeste(s: TreeSession): { texto: string; running: boolean } {
  if (s.status === "running") return { texto: "Running", running: true };
  if (s.status === "passed") return { texto: "Passed", running: false };
  if (s.status === "failed") {
    const linha = s.failure_summary?.split("\n")[0]?.trim();
    if (linha) return { texto: linha, running: false };
    if (s.failing_count != null) return { texto: `${s.failing_count} failing`, running: false };
    return { texto: "Failed", running: false };
  }
  return { texto: TRACO, running: false };
}

function janela(s: TreeSession): string {
  if (s.window) return formatShare(s.window.share, true);
  if (s.auth_kind === "api_key") return "n/a (API key)";
  return TRACO;
}

// Cabeçalho da sessão selecionada (Figma 117:4563, 117:4243, 117:4885). Os dados da árvore vêm de
// `entry.session`; skills e outputs só do detalhe, e só quando ele é da mesma sessão.
export function SessionHeader({ entry, detail }: { entry: FlatSession; detail: SessionDetail | null }) {
  const s = entry.session;
  const doDetalhe = detail != null && detail.key === s.key ? detail : null;
  // `stale` só vem do detalhe da sessão; ele vale mais que o status da árvore.
  const status = doDetalhe?.status ?? s.status;
  const rodando = status === "running";
  const teste = s.kind === "run_tests";
  const tag = tagDoStatus(status);
  const decorrido = useElapsed(s.duration_s, rodando);

  const linha1 = [
    STAGE_LABELS[entry.stage.stage],
    entry.attempt.round > 0 ? `Attempt ${entry.attempt.round}` : null,
    `session ${entry.index} of ${entry.total}`,
  ]
    .filter(Boolean)
    .join(" · ");

  const duracao = decorrido == null ? TRACO : formatDuration(decorrido);
  const modelo = doDetalhe?.model ?? s.model;
  const skills = doDetalhe?.skills ?? [];
  const modeloSkill = [modelo, ...skills].filter((x): x is string => !!x).join(" · ") || TRACO;
  const outputs = doDetalhe?.outputs ?? [];
  const resultado = teste ? resultadoDoTeste(s) : null;

  return (
    <header className={styles.header}>
      <div className={styles.top}>
        <div className={styles.titles}>
          <div className={styles.line1}>{linha1}</div>
          <div className={styles.line2}>{s.activity ?? TRACO}</div>
        </div>
        <div className={styles.status}>
          {rodando ? (
            <LiveTimer seconds={s.duration_s ?? 0} />
          ) : (
            tag && (
              <span className={styles.tag} data-tone={tag.tom}>
                {tag.texto}
              </span>
            )
          )}
        </div>
      </div>
      <div className={styles.fields}>
        {teste ? (
          <>
            <Campo rotulo="Provider">None · test command</Campo>
            <Campo rotulo="Command">
              <span className={styles.mono}>{s.command ?? TRACO}</span>
            </Campo>
          </>
        ) : (
          <>
            <Campo rotulo="Provider">
              <span className={styles.provider}>
                <ProviderLabel provider={s.provider} />
                {s.failover_from && (
                  <span className={styles.tag} data-tone="attention">
                    failover from {providerName(s.failover_from)}
                  </span>
                )}
              </span>
            </Campo>
            <Campo rotulo={skills.length > 0 ? "Model · skill" : "Model"}>
              <span className={styles.mono}>{modeloSkill}</span>
            </Campo>
          </>
        )}
        <Campo rotulo="Started">
          <span className={styles.mono}>{formatClock(s.started_at, true)}</span>
        </Campo>
        <Campo rotulo="Duration">
          {teste && rodando ? (
            <span className={`${styles.runningText} ${styles.mono}`}>{formatElapsed(decorrido ?? 0)} · running</span>
          ) : (
            duracao
          )}
        </Campo>
        <Campo rotulo="Tokens">{teste ? "— (no AI)" : tokensLine(s.tokens ?? null)}</Campo>
        <Campo rotulo="Cost">{teste ? TRACO : formatCost(s.tokens?.cost_usd ?? null)}</Campo>
        <Campo rotulo="5h window" title={teste ? undefined : (s.window_text ?? undefined)}>
          {teste ? TRACO : janela(s)}
        </Campo>
        <Campo rotulo="Result">
          {resultado ? (
            <span className={resultado.running ? styles.runningText : undefined}>{resultado.texto}</span>
          ) : outputs.length > 0 ? (
            outputs.join(", ")
          ) : (
            TRACO
          )}
        </Campo>
      </div>
    </header>
  );
}
