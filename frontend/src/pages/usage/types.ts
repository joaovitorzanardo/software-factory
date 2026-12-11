// Formato da API de Usage (`/api/usage` e `/api/usage/issues`).
export type TokensJson = {
  input: number;
  output: number;
  cache_write: number;
  cache_read: number;
  in: number;
  total: number;
  cost_usd: number | null;
};
export type ProjectRef = { id: string; name: string | null };
// Só as etapas que tiveram sessão.
export type StageCosts = Partial<Record<string, TokensJson>>;
// `members` só aparece no primeiro nível.
export type KindCost = { kind: string; label: string; sessions: number; cost: TokensJson; members?: KindCost[] };
export type UsageWindow = { utilization: number; resets_at: string; alert: boolean; alert_at: number };
export type UsageResponse = {
  period: { start: string; end: string };
  cards: {
    cost: TokensJson;
    cost_per_merged_issue: { cost_usd: number | null; merged: number };
    cost_per_issue: { median_usd: number | null; mean_usd: number | null; issues: number };
    window: UsageWindow | null;
  };
  by_project: { project: ProjectRef | null; issues: number; cost: TokensJson; share: number | null; stages: StageCosts }[];
  by_kind: { stage: string; cost: TokensJson; sessions: number; kinds: KindCost[] }[];
  token_mix: { stage: string; tokens: TokensJson; sessions: number; cost_per_session_usd: number | null }[];
  options: { projects: ProjectRef[]; types: string[]; epics: { identifier: string; title: string | null }[] };
  summary: string | null;
  notes: { by_kind: string | null; token_mix: string | null };
};
export type UsageIssue = {
  identifier: string;
  issue_id: string;
  title: string | null;
  url: string | null;
  project: ProjectRef | null;
  type: string | null;
  cost: TokensJson;
  stages: StageCosts;
  sessions: number;
  rounds: number;
  fixes: number;
  questions: number;
  median_multiple: number | null;
  outlier: boolean;
  drivers: string[];
};
export type UsageIssuesResponse = { items: UsageIssue[]; total: number; page: number; page_size: number; median_usd: number | null };
