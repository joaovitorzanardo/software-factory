import { provider } from "./fixtures";
import { accountLine, testLine, usageLine, usagePercent } from "./providerTexts";

const now = new Date("2026-12-11T12:00:00Z");

describe("providerTexts", () => {
  it("formats a connected subscription", () => {
    const p = provider("claude", {
      account_display: "j•••@gmail.com", plan_label: "Max plan",
      window: { utilization: 0.62, resets_at: "2026-12-11T14:30:00Z" },
      last_test: { tested_at: "2026-12-11T11:58:00Z" }, renewal: "expires", expires_at: "2027-11-20T00:00:00Z",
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
    expect(testLine(provider("claude", { last_test: { tested_at }, renewal: null }), now)).toBe(texto);
  });
  it("codex refreshes; expired wins over renewal", () => {
    expect(testLine(provider("codex", { last_test: null, renewal: "auto" }), now)).toBe("Not tested yet · Refreshes automatically");
    expect(testLine(provider("codex", { last_test: null, renewal: "auto", status: "expired" }), now)).toBe("Not tested yet · Sign-in expired");
  });
  it("clamps the usage", () => {
    expect(usagePercent(provider("claude", { window: { utilization: 1.2, resets_at: "2026-12-11T14:30:00Z" } }))).toBe(100);
  });
});
