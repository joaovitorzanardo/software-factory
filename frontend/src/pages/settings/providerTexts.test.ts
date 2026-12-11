import { provider } from "./fixtures";
import { accountLine, connectionAlert, methodLabel, testLine, testedLine, usageLine, usagePercent } from "./providerTexts";

const now = new Date("2026-12-11T12:00:00Z");

describe("providerTexts", () => {
  it("formats a connected subscription", () => {
    const p = provider("claude", {
      account_display: "j•••@gmail.com", plan_label: "Max plan",
      window: { utilization: 0.62, resets_at: "2026-12-11T14:30:00Z" },
      last_test: { tested_at: "2026-12-11T11:58:00Z", ok: true, error_code: null, http_status: null }, renewal: "expires", expires_at: "2027-11-20T00:00:00Z",
    });
    expect(accountLine(p)).toBe("Signed in as j•••@gmail.com · Max plan");
    expect(usageLine(p)).toBe("5-hour usage 62% · resets 14:30");
    expect(usagePercent(p)).toBe(62);
    expect(testLine(p, now)).toBe("Last tested 2 min ago · Sign-in expires Nov 2027");
  });
  it("omits what the API does not know", () => {
    const p = provider("claude", { account_display: null, plan_label: null, auth_method: "account", window: null, last_test: null, renewal: null, expires_at: null });
    expect(accountLine(p)).toBeNull();
    expect(usageLine(p)).toBe("Usage unavailable");
    expect(usagePercent(p)).toBeNull();
    expect(testLine(p, now)).toBe("Not tested yet");
  });
  it("shows only the mask of an API key", () => {
    expect(accountLine(provider("claude", { account_display: null, auth_method: "api_key", mask: "••••1234" }))).toBe("API key ••••1234");
  });
  it.each([
    ["2026-12-11T11:59:30Z", "Last tested just now"],
    ["2026-12-11T12:00:30Z", "Last tested just now"], // relógio do servidor adiantado
    ["2026-12-11T09:00:00Z", "Last tested 3 h ago"],
    ["2026-12-09T12:00:00Z", "Last tested 2 d ago"],
  ])("last tested %s", (tested_at, texto) => {
    expect(testLine(provider("claude", { last_test: { tested_at, ok: true, error_code: null, http_status: null }, renewal: null }), now)).toBe(texto);
  });
  it("codex refreshes; expired wins over renewal", () => {
    expect(testLine(provider("codex", { last_test: null, renewal: "auto" }), now)).toBe("Not tested yet · Refreshes automatically");
    expect(testLine(provider("codex", { last_test: null, renewal: "auto", status: "expired" }), now)).toBe("Not tested yet · Sign-in expired");
  });
  it("clamps the usage", () => {
    expect(usagePercent(provider("claude", { window: { utilization: 1.2, resets_at: "2026-12-11T14:30:00Z" } }))).toBe(100);
  });

  it("usage unavailable when expired", () => {
    const p = provider("claude", { status: "expired" });
    expect(usageLine(p)).toBe("Usage unavailable");
    expect(usagePercent(p)).toBeNull();
  });
  it("methodLabel", () => {
    expect(methodLabel("account")).toBe("Account (subscription)");
    expect(methodLabel("api_key")).toBe("API key");
    expect(methodLabel(null)).toBe("Not set");
  });
  it("testedLine today and on another day", () => {
    expect(testedLine("2026-12-11T14:28:00Z", cn)).toBe("Tested today at 14:28 · 2 min ago");
    expect(testedLine("2026-11-28T14:28:00Z", cn)).toBe("Tested Nov 28 at 14:28 · 13 d ago");
  });
});

const cn = new Date("2026-12-11T14:30:00Z");
const rejeitado = { tested_at: "2026-12-11T14:28:00Z", ok: false, error_code: "rejected", http_status: 401 };

describe("connectionAlert", () => {
  it("credential expired", () => {
    const p = provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z" });
    expect(connectionAlert(p, cn)).toEqual({ tone: "attention", title: "Sign-in expired",
      description: "Your Claude sign-in expired on Nov 28, 2026 at 14:28. Sign in again.", signIn: true, replaceKey: false, retry: false });
  });
  it("names Codex as ChatGPT in the expired text", () => {
    const p = provider("codex", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z" });
    expect(connectionAlert(p, cn)?.description).toBe("Your ChatGPT sign-in expired on Nov 28, 2026 at 14:28. Sign in again.");
  });
  it("rejected (account)", () => {
    const p = provider("claude", { status: "expired", status_reason: "test_rejected", last_test: rejeitado });
    expect(connectionAlert(p, cn)).toMatchObject({ tone: "danger",
      title: "Claude Code rejected the credential (401). Sign in again to reconnect.",
      description: "Tested today at 14:28 · 2 min ago", signIn: true, replaceKey: false, retry: true });
  });
  it("rejected (api key) asks to replace the key", () => {
    const p = provider("claude", { status: "expired", status_reason: "test_rejected", auth_method: "api_key", last_test: rejeitado });
    const n = connectionAlert(p, cn);
    expect(n?.title).toBe("Claude Code rejected the credential (401). Replace the key to reconnect.");
    expect(n).toMatchObject({ replaceKey: true, signIn: false, retry: true });
  });
  it.each([
    ["network", null, "Couldn't reach Codex. Check the network and retry."],
    ["blocked", 403, "The request to Codex was blocked before reaching the provider (403)."],
    ["provider_error", 500, "Codex returned an error (500)."],
    ["weird", null, "Connection test failed."],
  ])("test failed: %s", (error_code, http_status, title) => {
    const p = provider("codex", { status: "test_failed", status_reason: "test_failed",
      last_test: { tested_at: "2026-12-11T14:28:00Z", ok: false, error_code, http_status } });
    expect(connectionAlert(p, cn)).toMatchObject({ tone: "danger", title, description: "Tested today at 14:28 · 2 min ago", retry: true, signIn: false, replaceKey: false });
  });
  it("env credential rejected: no sign-in or replace actions", () => {
    const p = provider("claude", { status: "expired", status_reason: "test_rejected", auth_method: "api_key", managed_by_env: true, env_var: "ANTHROPIC_API_KEY", last_test: rejeitado });
    expect(connectionAlert(p, cn)).toMatchObject({ tone: "danger",
      title: "Claude Code rejected the credential (401). Update ANTHROPIC_API_KEY in .env to reconnect.",
      signIn: false, replaceKey: false, retry: true });
    const sem = provider("claude", { status: "expired", status_reason: "test_rejected", managed_by_env: true, env_var: null, last_test: { ...rejeitado, http_status: null } });
    expect(connectionAlert(sem, cn)?.title).toBe("Claude Code rejected the credential. Update the environment variable in .env to reconnect.");
  });
  it("env credential expired: points to the variable", () => {
    const p = provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z", managed_by_env: true, env_var: "CLAUDE_CODE_OAUTH_TOKEN" });
    expect(connectionAlert(p, cn)).toMatchObject({ signIn: false, replaceKey: false,
      description: "Your Claude sign-in expired on Nov 28, 2026 at 14:28. Update CLAUDE_CODE_OAUTH_TOKEN in .env." });
    const sem = provider("codex", { status: "expired", status_reason: "credential_expired", expired_at: null, managed_by_env: true, env_var: null });
    expect(connectionAlert(sem, cn)?.description).toBe("Your ChatGPT sign-in expired. Update the environment variable in .env.");
  });
  it("no notice when connected or disconnected", () => {
    expect(connectionAlert(provider("claude"), cn)).toBeNull();
    expect(connectionAlert(provider("claude", { status: "disconnected", auth_method: null, last_test: null }), cn)).toBeNull();
  });
  it("omits what the API does not know", () => {
    const rej = provider("claude", { status: "expired", status_reason: "test_rejected", last_test: { ...rejeitado, http_status: null } });
    expect(connectionAlert(rej, cn)?.title).toBe("Claude Code rejected the credential. Sign in again to reconnect.");
    const exp = provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: null });
    expect(connectionAlert(exp, cn)?.description).toBe("Your Claude sign-in expired. Sign in again.");
    const falha = provider("codex", { status: "test_failed", status_reason: "test_failed", last_test: null });
    const todos = [rej, exp, falha].map((p) => JSON.stringify(connectionAlert(p, cn))).join(" ");
    expect(todos).not.toMatch(/null"|NaN|Invalid Date|\(null\)/);
    expect(connectionAlert(falha, cn)).toMatchObject({ title: "Connection test failed.", description: null });
  });
});
