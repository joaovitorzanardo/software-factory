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
export type StepStatus = "done" | "running" | "waiting" | "failed" | "stopped" | "not_started";
export type PipelineStep = {
  stage: "plan" | "implement" | "review" | "done";
  status: StepStatus;
  duration_s: number | null;
  attempt: number | null;
  attempt_limit: number | null;
  started_at: string | null;
  finished_at: string | null;
};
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
  steps: PipelineStep[];
};
export type StageUsage = { tokens: { total: number; cost_usd: number | null }; round: number | null };
export type Stages = Record<"plan" | "implement" | "review", StageUsage>;
// Formato de question_json (ui/assemble.py).
export type QuestionData = {
  text: string | null;
  reason: string | null;
  reason_text: string | null;
  created_at: string | null;
  expires_at: string | null;
  expires_soon: boolean;
  comment_id: string | null;
  merge_approval: boolean;
  files: string[];
  sha: string | null;
  sha_short: string | null;
  answerable: boolean;
};

// Campos de expanded_json: /api/executions, /api/overview (active) e o header do detalhe.
export type IssueExpandedData = IssueRowData & {
  stages: Stages;
  status_block: {
    outcome: string | null;
    activity_text: string | null;
    outcome_text: string | null;
    resume_hint: string | null;
    retry_hint: string | null;
  } | null;
  question: QuestionData | null;
  failure: { text: string | null; created_at: string | null } | null;
  branch: string | null;
  last_test: { status: string; failing_count: number | null; failure_summary: string | null; finished_at: string | null } | null;
  pr: { number: number | null; url: string | null; state: string | null } | null;
  links: { linear: string | null; pr: string | null; branch: string | null; compare: string | null; temporal: string | null };
};
