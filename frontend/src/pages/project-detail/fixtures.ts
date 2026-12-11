import type { PipelineStep } from "../../api/types";
import type { ProjectDetailResponse, RecentRow } from "./types";

// Respostas de exemplo (a tela "Atlas" do Figma e a vazia) para os testes.
const STAGES = {
  plan: { tokens: { total: 1000, cost_usd: 0.21 }, round: null },
  implement: { tokens: { total: 5000, cost_usd: 0.86 }, round: null },
  review: { tokens: { total: 2000, cost_usd: 0.35 }, round: null },
};

function passos(...status: PipelineStep["status"][]): PipelineStep[] {
  const stages = ["plan", "implement", "review"] as const;
  return status.map((s, i) => ({
    stage: stages[i],
    status: s,
    duration_s: null,
    attempt: null,
    attempt_limit: null,
    started_at: null,
    finished_at: null,
  }));
}

function linha(identifier: string, title: string, state: string, steps: PipelineStep[]): RecentRow {
  return {
    identifier,
    title,
    url: null,
    stage: "review",
    state,
    attempt: 1,
    attempt_limit: 3,
    tokens: { total: 8000, cost_usd: 1.42 },
    updated_at: "2026-12-10T10:00:00Z",
    steps,
    stages: STAGES,
  };
}

export const ATLAS_FULL: ProjectDetailResponse = {
  header: {
    id: "atlas",
    name: "Atlas",
    prefix: "ATL",
    url: "https://linear.app/acme/project/atlas",
    repo: "acme/atlas",
    default_branch: "main",
    done: { merged: 18, since: "2026-09-03T00:00:00Z" },
    running: 6,
    repo_url: "https://github.com/acme/atlas",
  },
  empty: false,
  performance: {
    merged: { current: 18, previous: 14 },
    cycle_time_median_s: { current: 11520, previous: 14700 },
    first_pass_green: { current: 0.72, previous: 0.64 },
    human_interventions: { current: 5, previous: 7 },
    cost_per_merged_usd: { current: 1.42, previous: 1.6 },
  },
  up_next: {
    available: true,
    reason: null,
    fetched_at: "2026-12-11T10:00:00Z",
    total: 12,
    items: [
      {
        identifier: "ATL-148",
        title: "Add invitation expiry",
        url: "https://linear.app/acme/issue/ATL-148",
        type: "Feature",
        priority: { value: 2, label: "High" },
        todo_since: "2026-12-11T08:00:00Z",
        in_todo_s: 7200,
        blocked_by: [],
      },
    ],
  },
  about: {
    description: "Customer-facing web app.",
    links: { linear: "https://linear.app/acme/project/atlas", repo: "https://github.com/acme/atlas" },
    test_command: "npm test",
    labels: ["Feature", "Bug"],
  },
  where_time_and_money_go: [
    { stage: "plan", time_median_s: 840, cost_median_usd: 0.21, cost_share: 0.15 },
    { stage: "implement", time_median_s: 7560, cost_median_usd: 0.86, cost_share: 0.61 },
    { stage: "review", time_median_s: 3120, cost_median_usd: 0.35, cost_share: 0.24 },
  ],
  recent: [
    linha("ATL-140", "Fix login redirect", "failed", passos("done", "failed", "not_started")),
    linha("ATL-141", "Cover expiry edge cases", "merged", passos("done", "done", "done")),
  ],
  temporal_available: true,
  truncated: false,
};

export const ATLAS_EMPTY: ProjectDetailResponse = {
  ...ATLAS_FULL,
  header: { ...ATLAS_FULL.header, running: null, done: { merged: 0, since: null } },
  empty: true,
  performance: null,
  up_next: null,
  about: null,
  where_time_and_money_go: null,
  recent: null,
};
