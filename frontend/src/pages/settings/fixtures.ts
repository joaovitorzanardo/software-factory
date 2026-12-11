import type { Provider, ProviderId, ProvidersResponse } from "./types";

// Fixtures só de teste: provedor conectado, com todos os campos preenchidos.
export function provider(id: ProviderId, partial: Partial<Provider> = {}): Provider {
  return {
    id,
    label: id === "claude" ? "Claude Code" : "Codex",
    role: id === "claude" ? "primary" : "fallback",
    status: "connected",
    auth_method: "account",
    mask: null,
    managed_by_env: false,
    env_var: null,
    account_display: "j•••@gmail.com",
    plan_label: id === "claude" ? "Max plan" : "Plus plan",
    expires_at: "2027-11-20T00:00:00Z",
    renewal: id === "claude" ? "expires" : "auto",
    window: { utilization: 0.62, resets_at: "2026-12-11T14:30:00Z" },
    credential_source: "store",
    status_reason: null,
    expired_at: null,
    last_test: { tested_at: "2026-12-11T11:58:00Z", ok: true, error_code: null, http_status: null },
    error: null,
    disconnect_impact: null,
    ...partial,
  };
}

export function providersResponse(partial: Partial<ProvidersResponse> = {}): ProvidersResponse {
  return {
    config: { primary: "claude", fallback: "codex", failover: true },
    tasks: { state: "primary", text: "Tasks run on Claude Code.", resumes_at: null },
    connector: { title: "Failover", detail: "Switch to the fallback when the primary hits its limit.", can_toggle: true },
    providers: [provider("claude"), provider("codex")],
    ...partial,
  };
}
