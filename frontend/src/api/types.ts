// Formas das respostas de `/api/*` que a casca consome.
export type HeaderWindow = { utilization: number; resets_at: string; alert: boolean };
export type HeaderResponse = { window: HeaderWindow | null; needs_you_count: number; linear_url: string | null };
export type HealthResponse = {
  temporal: "ok" | "unreachable";
  linear_webhook: { last_received_at: string | null; recent: boolean };
  workspace: { projects: number; new: boolean };
};
export type SearchItem = { identifier: string; title: string; project: { id: string; name: string } | null; state: string | null };
export type SearchResponse = { items: SearchItem[] };
