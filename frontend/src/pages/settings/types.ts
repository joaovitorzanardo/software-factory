export type ProviderId = "claude" | "codex";
export type ProviderConfig = { primary: ProviderId; fallback: ProviderId | null; failover: boolean };
export type Provider = {
  id: ProviderId;
  label: string;
  role: "primary" | "fallback" | null;
  status: "connected" | "disconnected" | "expired" | "test_failed";
  auth_method: "api_key" | "account" | null;
  mask: string | null;
  managed_by_env: boolean;
  env_var: string | null;
  account_display: string | null;
  plan_label: string | null;
  expires_at: string | null;
  renewal: "auto" | "expires" | null;
  window: { utilization: number; resets_at: string } | null;
  last_test: { tested_at: string } | null;
  error: string | null;
  disconnect_impact: { code: string; text: string } | null;
};
export type ProvidersResponse = {
  config: ProviderConfig;
  tasks: { state: "primary" | "failover" | "paused" | "stopped"; text: string; resumes_at: string | null };
  connector: { title: string; detail: string; can_toggle: boolean };
  providers: Provider[];
};
