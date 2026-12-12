import { describe, expect, it } from "vitest";
import { formatAttempt, formatDuration, formatCost, formatRelative, formatTokens, waitingText } from "./format";

const now = new Date("2026-12-10T12:00:00Z");
const antes = (ms: number) => new Date(now.getTime() - ms).toISOString();

describe("format", () => {
  it("formatCost", () => {
    expect(formatCost(8.4)).toBe("$8.40");
    expect(formatCost(1284.07)).toBe("$1,284.07");
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(null)).toBe("—");
    expect(formatCost(Number.NaN)).toBe("—");
  });

  it("formatTokens full", () => {
    expect(formatTokens(124602)).toBe("124,602");
    expect(formatTokens(12480311)).toBe("12,480,311");
    expect(formatTokens(0)).toBe("—");
    expect(formatTokens(null)).toBe("—");
  });

  it("formatTokens compact", () => {
    expect(formatTokens(124602, "compact")).toBe("124.6K");
    expect(formatTokens(81200, "compact")).toBe("81.2K");
    expect(formatTokens(24800000, "compact")).toBe("24.8M");
    expect(formatTokens(950, "compact")).toBe("950");
    expect(formatTokens(0, "compact")).toBe("—");
    expect(formatTokens(999960, "compact")).toBe("1.0M");
    expect(formatTokens(999949, "compact")).toBe("999.9K");
  });

  it("formatRelative", () => {
    expect(formatRelative(antes(30_000), now)).toBe("just now");
    expect(formatRelative(antes(2 * 60_000), now)).toBe("2m ago");
    expect(formatRelative(antes(6 * 3_600_000), now)).toBe("6h ago");
    expect(formatRelative(antes(26 * 3_600_000), now)).toBe("1d ago");
    expect(formatRelative(null, now)).toBe("—");
    expect(formatRelative("não é data", now)).toBe("—");
    expect(formatRelative(new Date(now.getTime() + 60_000).toISOString(), now)).toBe("just now");
  });

  it("formatAttempt", () => {
    expect(formatAttempt(3, 5)).toBe("3/5");
    expect(formatAttempt(null, 5)).toBe("—");
    expect(formatAttempt(3, null)).toBe("—");
  });
});

describe("formatDuration", () => {
  it.each([[0, "0s"], [38, "38s"], [59.9, "59s"], [60, "1m 00s"], [108, "1m 48s"], [3599.6, "59m 59s"], [3600, "1h 00m"], [7560, "2h 06m"], [-3, "0s"]])(
    "formatDuration %s -> %s", (s, texto) => expect(formatDuration(s)).toBe(texto));
});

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
