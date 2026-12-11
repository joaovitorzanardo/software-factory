import type { HealthResponse } from "../../api/types";
import { costDelta, countDelta, temporalDown, waitingText, webhookNotice } from "./overview";
import type { OverviewResponse } from "./types";

const now = new Date("2026-12-10T12:00:00Z");

describe("waitingText", () => {
  it.each([
    ["2026-12-03T17:00:00Z", "2026-12-10T17:00:00Z", "waiting 6d 19h · times out in 5h"],
    ["2026-12-08T12:00:00Z", "2026-12-15T12:00:00Z", "waiting 2d · times out in 5d"],
    ["2026-12-08T09:00:00Z", "2026-12-15T09:00:00Z", "waiting 2d 3h · times out in 4d"],
    ["2026-12-10T11:48:00Z", "2026-12-10T12:30:00Z", "waiting 12m · times out in 30m"],
    ["2026-12-10T11:59:30Z", null, "waiting <1m"],
    ["2026-12-10T12:05:00Z", null, "waiting <1m"], // relógio adiantado
    ["2026-12-03T11:00:00Z", "2026-12-10T11:00:00Z", "waiting 7d 1h · timing out now"],
    [null, "2026-12-10T17:00:00Z", "times out in 5h"],
    [null, null, ""],
    ["invalid", "invalid", ""],
  ])("%s / %s", (since, expires, texto) => {
    expect(waitingText(since, expires, now)).toBe(texto);
  });
});

describe("deltas", () => {
  it("countDelta", () => {
    expect(countDelta(12, 9)).toEqual({ detail: "3 vs last week", trend: "up" });
    expect(countDelta(9, 12)).toEqual({ detail: "3 vs last week", trend: "down" });
    expect(countDelta(4, 4)).toEqual({ detail: "same as last week" });
    expect(countDelta(null, 4)).toEqual({});
    expect(countDelta(4, null)).toEqual({});
  });
  it("costDelta", () => {
    expect(costDelta(94, 100)).toEqual({ detail: "6% vs last week", trend: "down" });
    expect(costDelta(150, 100)).toEqual({ detail: "50% vs last week", trend: "up" });
    expect(costDelta(100.1, 100)).toEqual({ detail: "same as last week" }); // arredonda para 0%
    for (const [a, b] of [[10, 0], [10, null], [null, 10]] as const) expect(costDelta(a, b)).toEqual({});
  });
});

describe("estados", () => {
  const saude = (temporal: "ok" | "unreachable", recent: boolean): HealthResponse => ({
    temporal,
    linear_webhook: { last_received_at: null, recent },
    workspace: { projects: 1, new: false },
  });
  const visao = (extra: Partial<OverviewResponse> = {}): OverviewResponse => ({
    needs_you: [],
    active: [],
    temporal_available: true,
    cards: {
      active_issues: { current: 0, previous: 0 },
      merges: { current: 0, previous: 0 },
      cost: { current: { cost_usd: null }, previous: { cost_usd: null } },
    },
    ...extra,
  });
  const comPergunta = visao({ needs_you: [{} as OverviewResponse["needs_you"][number]] });

  it("temporalDown", () => {
    expect(temporalDown(saude("unreachable", true), visao())).toBe(true);
    expect(temporalDown(saude("ok", true), visao({ temporal_available: false }))).toBe(true);
    expect(temporalDown(saude("ok", true), visao())).toBe(false);
    expect(temporalDown(null, null)).toBe(false);
  });
  it("webhookNotice", () => {
    expect(webhookNotice(saude("ok", true), visao())).toBe("none");
    expect(webhookNotice(saude("ok", false), visao())).toBe("empty");
    expect(webhookNotice(saude("ok", false), comPergunta)).toBe("alert");
    expect(webhookNotice(saude("ok", false), visao({ active: [{} as OverviewResponse["active"][number]] }))).toBe("alert");
    expect(webhookNotice(saude("unreachable", false), visao())).toBe("none");
    expect(webhookNotice(saude("ok", false), visao({ temporal_available: false }))).toBe("none");
    expect(webhookNotice(null, visao())).toBe("none");
    expect(webhookNotice(saude("ok", false), null)).toBe("none");
  });
});
