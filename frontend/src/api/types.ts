// Tipos de /api/* usados por mais de uma tela ou pela casca. O que só uma tela usa fica em pages/<tela>/types.ts.
export type HeaderWindow = { utilization: number; resets_at: string; alert: boolean };
export type HeaderResponse = { window: HeaderWindow | null; needs_you_count: number; linear_url: string | null };
export type HealthResponse = {
  temporal: "ok" | "unreachable";
  linear_webhook: { last_received_at: string | null; recent: boolean };
  workspace: { projects: number; new: boolean };
};
export type SearchItem = { identifier: string; title: string; project: { id: string; name: string } | null; state: string | null };
export type SearchResponse = { items: SearchItem[] };
// Subconjunto comum das linhas de /api/executions, /api/overview (active) e /api/projects/{id} (recent).
export type IssueRowData = {
  identifier: string;
  title: string;
  url: string | null;
  stage: string | null;
  state: string | null;
  attempt: number | null;
  attempt_limit: number | null;
  tokens: { total: number; cost_usd: number | null };
  updated_at: string | null;
};
