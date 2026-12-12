import type {
  LogLine,
  DetailCardsData,
  ExecutionDetailResponse,
  SessionDetail,
  TokensBlock,
  TreeSession,
} from "./types";

function tokens(input: number, output: number, cost: number | null = null): TokensBlock {
  return { input, output, cache_write: 0, cache_read: 0, in: input, total: input + output, cost_usd: cost };
}

function ia(over: Partial<TreeSession> & Pick<TreeSession, "key" | "activity">): TreeSession {
  return {
    kind: "ai",
    round: 0,
    provider: "claude",
    model: "claude-opus-5-5",
    started_at: "2026-11-26T14:27:00Z",
    duration_s: 30,
    status: "completed",
    error: null,
    has_log: true,
    tokens: tokens(1000, 500),
    auth_kind: "subscription",
    failover_from: null,
    window: null,
    window_text: null,
    ...over,
  };
}

export const DETAIL_CARDS: DetailCardsData = {
  total_time_s: 272,
  tokens: { input: 93_500, output: 31_100, cache_write: 0, cache_read: 76_000, in: 93_500, total: 124_600, cost_usd: 0.84, cache_read_pct: 0.61 },
  cost: { cost_usd: 0.84, sessions_by_provider: { claude: 7, codex: 1 } },
  window_share: [{ provider: "claude", share: 0.12 }],
  fix_attempts: 3,
};

export const DETAIL: ExecutionDetailResponse = {
  header: {
    identifier: "COM-89",
    title: "Fix checkout timeout",
    url: "https://linear.app/x/issue/COM-89",
    stage: "implement",
    state: "running",
    attempt: 3,
    attempt_limit: 5,
    tokens: { total: 124_600, cost_usd: 0.84 },
    updated_at: "2026-11-26T14:31:32Z",
    steps: [
      { stage: "plan", status: "done", duration_s: 108, attempt: null, attempt_limit: null, started_at: "2026-11-26T14:27:00Z", finished_at: "2026-11-26T14:28:48Z" },
      { stage: "implement", status: "running", duration_s: 164, attempt: 3, attempt_limit: 5, started_at: "2026-11-26T14:28:48Z", finished_at: null },
      { stage: "review", status: "not_started", duration_s: null, attempt: null, attempt_limit: null, started_at: null, finished_at: null },
      { stage: "done", status: "not_started", duration_s: null, attempt: null, attempt_limit: null, started_at: null, finished_at: null },
    ],
    stages: {
      plan: { tokens: { total: 46_200, cost_usd: 0.2 }, round: 0 },
      implement: { tokens: { total: 78_400, cost_usd: 0.64 }, round: 3 },
      review: { tokens: { total: 0, cost_usd: null }, round: null },
    },
    status_block: { outcome: null, activity_text: "Running tests", outcome_text: null, resume_hint: null, retry_hint: null },
    question: null,
    failure: null,
    branch: "feat/com-89-fix-checkout-timeout",
    last_test: null,
    pr: null,
    links: { linear: "https://linear.app/x/issue/COM-89", pr: null, branch: null, compare: null, temporal: null },
    issue_id: "issue-89",
    project: { id: "commerce", name: "Commerce" },
    type: "Bug",
    epic: null,
    started_at: "2026-11-26T14:27:00Z",
    running_for_s: 272,
  },
  cards: DETAIL_CARDS,
  temporal_available: true,
  runs: [
    {
      stage: "plan",
      duration_s: 108,
      tokens: tokens(40_000, 6_200),
      attempt_limit: null,
      attempts: [
        {
          round: 0,
          status: "completed",
          started_at: "2026-11-26T14:27:00Z",
          duration_s: 108,
          tokens: tokens(40_000, 6_200),
          sessions: [
            ia({ key: "s-plan-0", activity: "generate_plan", duration_s: 108, tokens: tokens(40_000, 6_200, 0.2) }),
          ],
        },
      ],
    },
    {
      stage: "implement",
      duration_s: 164,
      tokens: tokens(53_500, 24_900),
      attempt_limit: 5,
      attempts: [
        {
          round: 0,
          status: "failed",
          started_at: "2026-11-26T14:28:48Z",
          duration_s: 40,
          tokens: tokens(10_000, 4_000),
          sessions: [
            ia({ key: "s-impl-0", activity: "implement", round: 0, duration_s: 40, status: "failed", error: "tests failed", tokens: tokens(10_000, 4_000) }),
          ],
        },
        {
          round: 1,
          status: "failed",
          started_at: "2026-11-26T14:29:30Z",
          duration_s: 30,
          tokens: tokens(8_000, 3_000),
          sessions: [
            ia({ key: "s-impl-1", activity: "implement_fix", round: 1, duration_s: 30, status: "failed", tokens: tokens(8_000, 3_000), auth_kind: "api_key" }),
          ],
        },
        {
          round: 2,
          status: "failed",
          started_at: "2026-11-26T14:30:10Z",
          duration_s: 25,
          tokens: tokens(7_000, 2_000),
          sessions: [
            ia({
              key: "s-impl-2",
              activity: "implement_fix",
              round: 2,
              provider: "codex",
              model: "gpt-5-codex",
              failover_from: "claude",
              duration_s: 25,
              status: "failed",
              tokens: tokens(7_000, 2_000),
            }),
          ],
        },
        {
          round: 3,
          status: "running",
          started_at: "2026-11-26T14:30:50Z",
          duration_s: 90,
          tokens: tokens(8_500, 4_300),
          sessions: [
            ia({
              key: "s-impl-3a",
              activity: "analyze_failure",
              round: 3,
              duration_s: 41,
              tokens: tokens(6_100, 2_800, 0.06),
              window: { provider: "claude", share: 0.01, resets_at: "2026-11-26T18:00:00Z" },
              window_text: "Used 1% of the 5-hour window",
            }),
            ia({ key: "s-impl-3b", activity: "implement_fix", round: 3, duration_s: 19, tokens: tokens(3_000, 1_400) }),
            {
              key: "s-impl-3c",
              kind: "run_tests",
              activity: null,
              round: 3,
              provider: null,
              model: null,
              started_at: "2026-11-26T14:31:30Z",
              duration_s: 31,
              status: "running",
              error: null,
              has_log: true,
              command: "npm test",
              exit_code: null,
            },
          ],
        },
      ],
    },
  ],
};

export const SESSION_AI: SessionDetail = {
  ...DETAIL.runs[1]!.attempts[3]!.sessions[0]!,
  status: "completed",
  issue_id: "issue-89",
  stage: "implement",
  skills: ["systematic-debugging"],
  outputs: ["analysis.md", "plan.md"],
  finished_at: "2026-11-26T14:31:31Z",
  issue: { identifier: "COM-89", title: "Fix checkout timeout" },
};

export const SESSION_TESTS: SessionDetail = {
  ...DETAIL.runs[1]!.attempts[3]!.sessions[2]!,
  issue_id: "issue-89",
  stage: "implement",
  skills: [],
  outputs: [],
  finished_at: null,
  issue: { identifier: "COM-89", title: "Fix checkout timeout" },
};

function logLine(ts: string, level: string, text: string): LogLine {
  return { ts: `2026-11-26T${ts}.000+00:00`, level, text };
}

// Mock 141:4228 (log pausado): testes ao vivo, última linha RUN.
export const LOG_LINES_TESTS: LogLine[] = [
  logLine("14:31:09", "INFO", "Running test_command from .factory.toml: npm test"),
  logLine("14:31:10", "INFO", "> commerce@2.4.0 test  ·  vitest run"),
  logLine("14:31:13", "INFO", "PASS  cart/cart.test.ts (12 tests) 1.2s"),
  logLine("14:31:15", "INFO", "PASS  payments/gateway.test.ts (9 tests) 2.1s"),
  logLine("14:31:16", "INFO", "PASS  payments/refund.test.ts (6 tests) 0.8s"),
  logLine("14:31:18", "INFO", "PASS  orders/orders.test.ts (15 tests) 1.9s"),
  logLine("14:31:40", "RUN", "checkout/checkout.test.ts > completes order within SLA …"),
];

// Mock 117:4519 (sessão de IA concluída): 11 linhas no mock.
export const LOG_LINES_AI: LogLine[] = [
  logLine("14:30:09", "INFO", "Sandbox created (template claude)."),
  logLine("14:30:11", "INFO", "Cloned factory/COM-89 at 9c41e2d (depth 50)."),
  logLine("14:30:12", "INFO", "Skill systematic-debugging installed."),
  logLine("14:30:14", "INFO", "Prompt: test output of attempt 2 + last 3 attempts."),
  logLine("14:30:21", "INFO", "Read  src/payments/gateway-client.ts"),
  logLine("14:30:26", "INFO", "Read  tests/checkout/checkout.test.ts"),
  logLine("14:30:31", "INFO", "Bash  npx vitest run checkout --reporter verbose"),
  logLine("14:30:38", "INFO", "Root cause: gateway client waits on a 35s upstream timeout."),
  logLine("14:30:47", "INFO", "Wrote /home/user/fix/analysis.md"),
  logLine("14:30:50", "INFO", "Wrote /home/user/fix/plan.md"),
  logLine("14:30:50", "INFO", "Session finished · 6.1K in · 2.8K out · $0.06"),
];
