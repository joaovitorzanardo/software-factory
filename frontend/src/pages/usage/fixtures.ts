import type { TokensJson, UsageIssuesResponse, UsageResponse } from "./types";

// Custo sem repartição de tokens, só para as barras.
function custo(usd: number | null, total = 0): TokensJson {
  return { input: 0, output: 0, cache_write: 0, cache_read: 0, in: 0, total, cost_usd: usd };
}

export const usageFixture: UsageResponse = {
  period: { start: "2026-11-28", end: "2026-12-11" },
  cards: {
    cost: custo(412.8, 24_800_000),
    cost_per_merged_issue: { cost_usd: 22.93, merged: 18 },
    cost_per_issue: { median_usd: 14.1, mean_usd: 17.2, issues: 24 },
    window: { utilization: 0.62, resets_at: "2026-12-11T14:30:00+00:00", alert: false, alert_at: 0.8 },
  },
  by_project: [
    {
      project: { id: "p-atlas", name: "Atlas" },
      issues: 9,
      cost: custo(168.4),
      share: 0.408,
      stages: { plan: custo(18.2), implement: custo(82.1), review: custo(68.1) },
    },
    {
      project: { id: "p-mobile", name: "Mobile app" },
      issues: 1,
      cost: custo(22.3),
      share: 0.054,
      stages: { plan: custo(3.3), implement: custo(9.9), review: custo(9.1) },
    },
  ],
  by_kind: [
    {
      stage: "plan",
      cost: custo(49.0),
      sessions: 24,
      kinds: [{ kind: "plan", label: "Planning", sessions: 24, cost: custo(49.0) }],
    },
    {
      stage: "implement",
      cost: custo(190.0),
      sessions: 55,
      kinds: [
        { kind: "implement", label: "Implementation", sessions: 21, cost: custo(92.4) },
        { kind: "analyze", label: "Failure analysis", sessions: 34, cost: custo(38.7) },
      ],
    },
    {
      stage: "review",
      cost: custo(173.8),
      sessions: 88,
      kinds: [{ kind: "lens", label: "Review lenses", sessions: 88, cost: custo(71.6) }],
    },
  ],
  token_mix: [
    {
      stage: "plan",
      tokens: { input: 40, cache_write: 180, cache_read: 720, output: 60, in: 940, total: 1000, cost_usd: 49.0 },
      sessions: 24,
      cost_per_session_usd: 2.04,
    },
    {
      stage: "review",
      tokens: { input: 40, cache_write: 180, cache_read: 720, output: 60, in: 940, total: 1000, cost_usd: 173.8 },
      sessions: 165,
      cost_per_session_usd: 1.05,
    },
  ],
  options: {
    projects: [
      { id: "p-atlas", name: "Atlas" },
      { id: "p-mobile", name: "Mobile app" },
    ],
    types: ["Bug", "Feature"],
    epics: [{ identifier: "PER-11", title: "Criar GUI" }],
  },
  summary: "Review takes the largest share of the spend in this period.",
  notes: {
    by_kind: "Failure analysis runs after a red test.",
    token_mix: "Most input comes from the cache.",
  },
};

export const issuesFixture: UsageIssuesResponse = {
  total: 24,
  page: 1,
  page_size: 5,
  median_usd: 14.1,
  items: [
    {
      identifier: "ATL-142",
      issue_id: "i-atl-142",
      title: "Add workspace permissions",
      url: "https://linear.app/x/issue/ATL-142",
      project: { id: "p-atlas", name: "Atlas" },
      type: "Feature",
      cost: custo(58.4),
      stages: { plan: custo(3.0), implement: custo(31.4), review: custo(24.0) },
      sessions: 41,
      rounds: 3,
      fixes: 6,
      questions: 2,
      median_multiple: 4.14,
      outlier: true,
      drivers: ["5 red-test fix attempts", "3 review rounds"],
    },
    {
      identifier: "COM-94",
      issue_id: "i-com-94",
      title: "Coupon stacking rules",
      url: "https://linear.app/x/issue/COM-94",
      project: { id: "p-commerce", name: "Commerce" },
      type: "Feature",
      cost: custo(15.6),
      stages: { plan: custo(2.1), implement: custo(7.0), review: custo(6.5) },
      sessions: 11,
      rounds: 1,
      fixes: 0,
      questions: 0,
      median_multiple: 1.11,
      outlier: false,
      drivers: ["Straight path"],
    },
  ],
};
