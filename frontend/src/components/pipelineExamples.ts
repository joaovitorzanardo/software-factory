import type { IssueExpandedData, PipelineStep, StageUsage, StepStatus } from "../api/types";
import type { PillState } from "./StatusPill";

// Exemplos dos seis estados (Figma 214:5120) para a galeria e os testes; "agora" fixo.
export const PIPELINE_NOW = new Date("2026-12-10T12:00:00Z");

const LINEAR = "https://linear.app";

type Etapa = [StepStatus, number | null] | [StepStatus, number | null, string];

function passos(plan: Etapa, implement: Etapa, review: Etapa, done: Etapa): PipelineStep[] {
  const nomes = ["plan", "implement", "review", "done"] as const;
  return [plan, implement, review, done].map(([status, duration_s, finished_at], i) => ({
    stage: nomes[i],
    status,
    duration_s,
    attempt: null,
    attempt_limit: null,
    started_at: null,
    finished_at: finished_at ?? null,
  }));
}

const uso = (total: number, round: number | null = null): StageUsage => ({ tokens: { total, cost_usd: null }, round });
const SEM_USO = { plan: uso(0), implement: uso(0), review: uso(0) };
const SEM_STATUS = { outcome: null, activity_text: null, outcome_text: null, resume_hint: null, retry_hint: null };

function base(identifier: string, title: string, stage: string, state: string, steps: PipelineStep[]): IssueExpandedData {
  return {
    identifier,
    title,
    url: null,
    stage,
    state,
    attempt: null,
    attempt_limit: null,
    tokens: { total: 0, cost_usd: null },
    updated_at: null,
    steps,
    stages: SEM_USO,
    status_block: null,
    question: null,
    failure: null,
    branch: null,
    last_test: null,
    pr: null,
    links: { linear: LINEAR, pr: null, branch: null, compare: null, temporal: null },
  };
}

export const PIPELINE_EXAMPLES: Record<PillState, IssueExpandedData> = {
  waiting: {
    ...base("COM-89", "Fix checkout timeout", "implement", "waiting", passos(["done", 108], ["waiting", null], ["not_started", null], ["not_started", null])),
    stages: { ...SEM_USO, plan: uso(46200) },
    status_block: SEM_STATUS,
    question: { text: "Retry with a mocked payment gateway, or fix the real 30s timeout?", reason: null, reason_text: "The analysis needs a decision", created_at: null, expires_at: null, expires_soon: false, comment_id: null, merge_approval: false, files: [], sha: null, sha_short: null, answerable: false },
    branch: "factory/COM-89",
    last_test: { status: "failed", failing_count: null, failure_summary: "checkout.test.ts exceeded 30s", finished_at: null },
  },
  running: {
    ...base("ATL-157", "Bulk invite members from CSV", "implement", "running", passos(["done", 72], ["running", 250], ["not_started", null], ["not_started", null])),
    stages: { ...SEM_USO, plan: uso(38100) },
    status_block: { ...SEM_STATUS, activity_text: "Claude is implementing the plan (implement_plan)." },
    branch: "factory/ATL-157",
  },
  merged: {
    ...base("ATL-140", "Add audit log export", "done", "merged", passos(["done", 123], ["done", 1120], ["done", 372], ["done", null])),
    stages: { ...SEM_USO, review: uso(0, 2) },
    status_block: { ...SEM_STATUS, outcome: "merged", outcome_text: "Squash merged into main · PR #42." },
    branch: "factory/ATL-140",
    last_test: { status: "passed", failing_count: null, failure_summary: null, finished_at: null },
    pr: { number: 42, url: "https://github.com/acme/app/pull/42", state: "merged" },
  },
  stopped: {
    ...base("COM-87", "Refine payment validation", "implement", "stopped", passos(["done", 90], ["stopped", null, "2026-12-07T12:00:00Z"], ["not_started", null], ["not_started", null])),
    status_block: { ...SEM_STATUS, outcome_text: "The issue was paused in Linear.", resume_hint: "Move it back to To Do to resume from the last checkpoint." },
    branch: "factory/COM-87",
    last_test: { status: "failed", failing_count: 2, failure_summary: null, finished_at: null },
  },
  failed: {
    ...base("INF-54", "Fix deployment health check", "implement", "failed", passos(["done", 65], ["failed", 362], ["not_started", null], ["not_started", null])),
    status_block: { ...SEM_STATUS, retry_hint: "Move the issue back to In Progress to retry." },
    failure: { text: "clone_branch failed: remote branch factory/INF-54 not found.", created_at: null },
    branch: "factory/INF-54",
  },
  queued: {
    ...base("ATL-138", "Add organization settings", "plan", "queued", passos(["not_started", null], ["not_started", null], ["not_started", null], ["not_started", null])),
    status_block: { ...SEM_STATUS, outcome_text: "Waiting for ATL-131 to be done.", resume_hint: "Planning starts automatically when it is." },
  },
};
