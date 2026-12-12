// Formato de GET /api/executions/{ref} e GET /api/sessions/{key} (ver src/software_factory/ui/assemble.py).
import type { IssueExpandedData } from "../../api/types";

export type TokensBlock = {
  input: number;
  output: number;
  cache_write: number;
  cache_read: number;
  in: number;
  total: number;
  cost_usd: number | null;
};

export type SessionWindow = { provider: string | null; share: number; resets_at: string };

// Campos de IA ausentes em `kind === "run_tests"` e vice-versa.
export type TreeSession = {
  key: string;
  kind: string | null;
  activity: string | null;
  round: number | null;
  provider: string | null;
  model: string | null;
  started_at: string | null;
  duration_s: number | null;
  status: string | null;
  error: string | null;
  has_log: boolean;
  tokens?: TokensBlock | null;
  auth_kind?: "subscription" | "api_key" | null;
  failover_from?: string | null;
  window?: SessionWindow | null;
  window_text?: string | null;
  command?: string | null;
  exit_code?: number | null;
  failing_count?: number | null;
  failure_summary?: string | null;
};

export type TreeAttempt = {
  round: number;
  status: string | null;
  started_at: string | null;
  duration_s: number | null;
  tokens: TokensBlock | null;
  sessions: TreeSession[];
};

export type TreeStage = {
  stage: "plan" | "implement" | "review";
  duration_s: number | null;
  tokens: TokensBlock | null;
  attempt_limit: number | null;
  attempts: TreeAttempt[];
};

export type DetailCardsData = {
  total_time_s: number | null;
  tokens: TokensBlock & { cache_read_pct: number | null };
  cost: { cost_usd: number | null; sessions_by_provider: Record<string, number> };
  window_share: { provider: string; share: number }[] | null;
  fix_attempts: number;
};

// A API manda `merge_approval` em `question` (assemble.py), que api/types ainda não declara.
export type ExecutionHeaderData = Omit<IssueExpandedData, "question"> & {
  question: (NonNullable<IssueExpandedData["question"]> & { merge_approval?: boolean }) | null;
  issue_id: string;
  project: { id: string; name: string } | null;
  type: string | null;
  epic: { identifier: string; title: string | null } | null;
  started_at: string | null;
  running_for_s: number | null;
};

export type ExecutionDetailResponse = {
  header: ExecutionHeaderData;
  cards: DetailCardsData;
  runs: TreeStage[];
  temporal_available: boolean;
};

export type SessionDetail = TreeSession & {
  issue_id: string | null;
  stage: string | null;
  skills: string[];
  outputs: string[];
  finished_at: string | null;
  issue: { identifier: string; title: string | null };
};

export type LogLine = { ts: string; level: string; text: string };

export type LogPage = { lines: LogLine[]; next_cursor: number; done: boolean };

export type LogTab = "all" | "info" | "error";
