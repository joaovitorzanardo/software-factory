import type { PipelineStep, Stages, StepStatus } from "../api/types";
import { formatDuration, formatRelative, formatTokens } from "./format";
import type { PillState } from "./StatusPill";

export type Tone = "running" | "attention" | "danger" | "success" | "neutral" | "pending";

const TOM_DO_ESTADO: Record<PillState, Tone> = {
  running: "running",
  waiting: "attention",
  failed: "danger",
  merged: "success",
  stopped: "neutral",
  queued: "neutral",
};
const TOM_DO_PASSO: Record<StepStatus, Tone> = {
  done: "success",
  running: "running",
  waiting: "attention",
  failed: "danger",
  stopped: "neutral",
  not_started: "pending",
};

export function stateTone(state: PillState): Tone {
  return TOM_DO_ESTADO[state];
}

export function stepTone(status: StepStatus): Tone {
  return TOM_DO_PASSO[status];
}

// Etapa em foco: a da issue, em andamento ou parada esperando alguém.
// A API guarda a última execução de cada etapa, então só o estágio da issue conta.
export function isCurrentStep(step: PipelineStep, issueStage: string | null): boolean {
  return step.stage === issueStage && ["running", "waiting", "failed", "stopped"].includes(step.status);
}

// Estados em que a issue não vai mais rodar teste: o texto fica "not run", não "not run yet".
export function semExecucao(state: string | null): boolean {
  return ["failed", "stopped", "merged"].includes(state ?? "");
}

// O detalhe só ganha cor nas etapas ativas, com pergunta ou com falha.
export function hasDetailTone(status: StepStatus): boolean {
  return ["running", "attention", "danger"].includes(stepTone(status));
}

// Merged pinta tudo como feito, mesmo etapas que a API devolve not_started (issue entregue por fora).
export function displaySteps(steps: PipelineStep[], state: string | null): PipelineStep[] {
  return state === "merged" ? steps.map((s) => ({ ...s, status: "done" })) : steps;
}

export type DetailContext = { state: string | null; stages?: Stages; outcome?: string | null; now: Date };

// Texto curto sob o nome da etapa; null quando não há o que mostrar.
export function stepDetail(step: PipelineStep, steps: PipelineStep[], ctx: DetailContext): string | null {
  const duracao = step.duration_s == null ? null : formatDuration(step.duration_s);
  if (step.stage === "done") {
    if (step.status !== "done") return "squash merge";
    return ctx.outcome === "merged" ? "squash merged" : null;
  }
  switch (step.status) {
    case "done": {
      if (duracao == null) return null;
      const uso = ctx.stages?.[step.stage];
      let extra: string | null = null;
      if (uso) {
        if (step.stage === "review" && uso.round != null && uso.round >= 2) extra = `${uso.round} rounds`;
        else if (uso.tokens.total > 0) extra = `${formatTokens(uso.tokens.total, "compact")} tokens`;
      }
      return extra ? `${duracao} · ${extra}` : duracao;
    }
    case "running": {
      const rotulo = step.attempt != null && step.attempt >= 1 && step.attempt_limit != null ? `attempt ${step.attempt}/${step.attempt_limit}` : "running";
      return duracao ? `${rotulo} · ${duracao}` : rotulo;
    }
    case "waiting":
      return "waiting for answer";
    case "failed":
      return duracao ? `failed after ${duracao}` : "failed";
    case "stopped":
      return step.finished_at ? `stopped ${formatRelative(step.finished_at, ctx.now)}` : "stopped";
    case "not_started":
      return ctx.state === "queued" && steps[0] === step ? "waiting" : "not started";
  }
}
