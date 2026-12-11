// Contrato de GET /api/projects (cards da tela Projects).
export type ProjectCardData = {
  id: string;
  name: string;
  prefix: string | null;
  description: string | null;
  tokens: { total: number; cost_usd: number | null };
  cost_series: { date: string; cost_usd: number | null }[];
  cost_7d_usd: number | null;
  executions: { total: number; completed: number };
  failures: { count: number; rate: number | null; previous_rate: number | null; trend: "up" | "down" | "flat" | null } | null;
  running: number | null;
  queued: number | null;
  needs_you: boolean;
  last_activity: { identifier: string; title: string; state: string | null; at: string } | null;
};

export type ProjectsResponse = {
  items: ProjectCardData[];
  options: { types: string[] };
  temporal_available: boolean;
  truncated: boolean;
};
