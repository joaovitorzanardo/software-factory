import type { IssueRowData, Stages } from "../../api/types";

// Contrato de GET /api/projects/{id}.
export type Pair = { current: number | null; previous: number | null };
export type ProjectHeader = {
  id: string;
  name: string;
  prefix: string | null;
  url: string | null;
  repo: string | null;
  default_branch: string | null;
  done: { merged: number; since: string | null };
  running: number | null;
  repo_url: string | null;
};
export type Performance = {
  merged: Pair;
  cycle_time_median_s: Pair;
  first_pass_green: Pair;
  human_interventions: Pair;
  cost_per_merged_usd: Pair;
};
export type UpNextItem = {
  identifier: string;
  title: string;
  url: string | null;
  type: string;
  priority: { value: number; label: string | null };
  todo_since: string | null;
  in_todo_s: number;
  blocked_by: { identifier: string; title: string; state: string | null; url: string | null }[];
};
export type UpNext = {
  available: boolean;
  reason: "not_configured" | "unavailable" | null;
  fetched_at: string | null;
  total: number | null;
  items: UpNextItem[];
};
export type About = {
  description: string | null;
  links: { linear: string | null; repo: string | null };
  test_command: string | null;
  labels: string[];
};
export type StageSpend = {
  stage: "plan" | "implement" | "review";
  time_median_s: number | null;
  cost_median_usd: number | null;
  cost_share: number | null;
};
export type RecentRow = IssueRowData & { stages: Stages };
export type ProjectDetailResponse = {
  header: ProjectHeader;
  empty: boolean;
  performance: Performance | null;
  up_next: UpNext | null;
  about: About | null;
  where_time_and_money_go: StageSpend[] | null;
  recent: RecentRow[] | null;
  temporal_available: boolean;
  truncated: boolean;
};
