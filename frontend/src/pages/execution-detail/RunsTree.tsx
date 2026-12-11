import { useState } from "react";
import type { PipelineStep } from "../../api/types";
import { formatElapsed } from "../../components/LiveTimer";
import { stepTone } from "../../components/pipeline";
import { formatDuration, formatTokens } from "../../components/format";
import { STAGE_LABELS } from "../../components/StageLabel";
import { TrackNode } from "../../components/TrackNode";
import { attemptLabel } from "./detail";
import { ProviderLabel } from "./ProviderLabel";
import styles from "./RunsTree.module.css";
import type { TokensBlock, TreeAttempt, TreeSession, TreeStage } from "./types";
import { useElapsed } from "./useExecutionDetail";

const TRACO = "—";
const ORDEM_SEM_STEPS = ["plan", "implement", "review"] as const;

type Props = {
  steps: PipelineStep[];
  runs: TreeStage[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
};

function attemptId(stage: TreeStage, attempt: TreeAttempt): string {
  return `${stage.stage}:${attempt.round}`;
}

// Etapa com uma só tentativa inicial (Planning) mostra as sessões direto sob a etapa.
function semTentativas(stage: TreeStage): boolean {
  return stage.attempts.length === 1 && stage.attempts[0]!.round === 0;
}

function idDaSelecao(runs: TreeStage[], key: string | null): string | null {
  if (key == null) return null;
  for (const stage of runs) {
    if (semTentativas(stage)) continue;
    for (const attempt of stage.attempts) {
      if (attempt.sessions.some((s) => s.key === key)) return attemptId(stage, attempt);
    }
  }
  return null;
}

function tokensCompactos(t: TokensBlock | null | undefined): string | null {
  return t ? formatTokens(t.total, "compact") : null;
}

function provedoresDeIA(attempt: TreeAttempt): string[] {
  const vistos: string[] = [];
  for (const s of attempt.sessions) {
    if (s.kind === "run_tests" || s.provider == null || vistos.includes(s.provider)) continue;
    vistos.push(s.provider);
  }
  return vistos;
}

export function RunsTree({ steps, runs, selectedKey, onSelect }: Props) {
  // Abertas: a da seleção; ao trocar a seleção, a nova tentativa abre (as demais ficam como estão).
  const [abertas, setAbertas] = useState<Set<string>>(() => {
    const id = idDaSelecao(runs, selectedKey);
    return new Set(id ? [id] : []);
  });
  const [vista, setVista] = useState(selectedKey);
  if (vista !== selectedKey) {
    setVista(selectedKey);
    const id = idDaSelecao(runs, selectedKey);
    if (id && !abertas.has(id)) setAbertas(new Set(abertas).add(id));
  }

  function alternar(id: string) {
    const prox = new Set(abertas);
    if (!prox.delete(id)) prox.add(id);
    setAbertas(prox);
  }

  const etapas: { key: string; stage: string; step: PipelineStep | null; run: TreeStage | null }[] =
    steps.length > 0
      ? steps.map((step) => ({ key: step.stage, stage: step.stage, step, run: runs.find((r) => r.stage === step.stage) ?? null }))
      : ORDEM_SEM_STEPS.flatMap((stage) => {
          const run = runs.find((r) => r.stage === stage);
          return run ? [{ key: stage, stage, step: null, run }] : [];
        });

  return (
    <section className={styles.panel} aria-labelledby="runs-tree-title">
      <h2 id="runs-tree-title" className={styles.title}>Runs & sessions</h2>
      {etapas.length === 0 ? (
        <p className={styles.empty}>No sessions yet</p>
      ) : (
        <ul className={styles.stages}>
          {etapas.map(({ key, stage, step, run }) => (
            <li key={key} className={styles.stage} data-stage={stage}>
              <div className={styles.stageRow}>
                <span className={styles.stageDot} data-tone={stepTone(step?.status ?? "not_started")} aria-hidden="true" />
                <span className={styles.stageName}>{Object.hasOwn(STAGE_LABELS, stage) ? STAGE_LABELS[stage as keyof typeof STAGE_LABELS] : stage}</span>
                <span className={styles.stageDuration}>{run?.duration_s != null ? formatDuration(run.duration_s) : TRACO}</span>
              </div>
              {run && run.attempts.length > 0 && (
                <ul className={styles.children}>
                  {semTentativas(run) ? (
                    <Sessions attempt={run.attempts[0]!} selectedKey={selectedKey} onSelect={onSelect} />
                  ) : (
                    run.attempts.map((attempt, i) => {
                      const id = attemptId(run, attempt);
                      const aberta = abertas.has(id);
                      const falhou = attempt.status === "failed";
                      const dur = attempt.duration_s != null ? formatDuration(attempt.duration_s) : null;
                      const tok = tokensCompactos(attempt.tokens);
                      const stats = [dur, tok].filter((p): p is string => p != null && p !== TRACO).join(" · ") || TRACO;
                      return (
                        <li key={id}>
                          <button
                            type="button"
                            className={styles.attempt}
                            aria-expanded={aberta}
                            data-status={falhou ? "failed" : undefined}
                            onClick={() => alternar(id)}
                          >
                            <span className={styles.chevron} aria-hidden="true">{aberta ? "⌄" : "›"}</span>
                            <span className={styles.attemptName}>{attemptLabel(run, attempt, i === run.attempts.length - 1)}</span>
                            <span className={styles.providers}>
                              {provedoresDeIA(attempt).map((p) => (
                                <ProviderLabel key={p} provider={p} iconOnly />
                              ))}
                            </span>
                            <span className={styles.attemptStats}>
                              {falhou ? "✕ " : ""}
                              {stats}
                            </span>
                          </button>
                          {aberta && (
                            <ul className={styles.sessions}>
                              <Sessions attempt={attempt} selectedKey={selectedKey} onSelect={onSelect} />
                            </ul>
                          )}
                        </li>
                      );
                    })
                  )}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Sessions({ attempt, selectedKey, onSelect }: { attempt: TreeAttempt; selectedKey: string | null; onSelect: (key: string) => void }) {
  return (
    <>
      {attempt.sessions.map((s) => (
        <SessionRow key={s.key} session={s} selected={s.key === selectedKey} onSelect={onSelect} />
      ))}
    </>
  );
}

function SessionRow({ session: s, selected, onSelect }: { session: TreeSession; selected: boolean; onSelect: (key: string) => void }) {
  const rodando = s.status === "running";
  const decorrido = useElapsed(s.duration_s, rodando);
  const duracao = decorrido == null ? TRACO : rodando ? formatElapsed(decorrido) : formatDuration(decorrido);
  const testes = s.kind === "run_tests";
  const tokens = tokensCompactos(s.tokens);
  return (
    <li>
      <button
        type="button"
        className={styles.session}
        aria-current={selected ? "true" : undefined}
        data-status={s.status ?? undefined}
        onClick={() => onSelect(s.key)}
      >
        <span className={styles.sessionDot} aria-hidden="true" />
        <span className={styles.sessionMain}>
          <span className={styles.activity}>{s.activity ?? (testes ? "run_tests" : TRACO)}</span>
          {testes ? (
            <span className={styles.sub}>{`${s.command ?? "test command"} · no AI`}</span>
          ) : (
            <span className={styles.sub}>
              <ProviderLabel provider={s.provider} />
            </span>
          )}
        </span>
        <span className={styles.sessionSide}>
          <span className={styles.sessionDuration}>{duracao}</span>
          {rodando && testes ? <TrackNode status="running" /> : tokens && !testes ? <span className={styles.sessionTokens}>{tokens}</span> : null}
        </span>
      </button>
    </li>
  );
}
