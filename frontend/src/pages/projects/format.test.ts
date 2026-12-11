import { describe, expect, it } from "vitest";
import { comparisonLabel, failureDetail, periodLabel, tokensLabel } from "./format";

const range = { period: "range", from: "2026-12-01", to: "2026-12-07" } as const;

describe("tokensLabel", () => {
  it.each([
    [12_400_000, "12.40M"],
    [999_996, "1.00M"],
    [82_410, "82.4K"],
    [950, "950"],
    [0, "0"],
  ])("%d", (n, t) => expect(tokensLabel(n)).toBe(t));
});

describe("rótulos do período", () => {
  it("título e comparação", () => {
    expect(periodLabel({ period: "14d" })).toBe("Last 14 days");
    expect(periodLabel(range)).toBe("Dec 1 – Dec 7");
    expect(comparisonLabel({ period: "today" })).toBe("today");
    expect(comparisonLabel({ period: "week" })).toBe("last 7 days");
    expect(comparisonLabel({ period: "14d" })).toBe("last 14 days");
    expect(comparisonLabel(range)).toBe("Dec 1 – Dec 7");
  });
});

describe("failureDetail", () => {
  const f = (rate: number | null, trend: "up" | "down" | "flat" | null) =>
    failureDetail({ count: 1, rate, previous_rate: null, trend }, { period: "week" });

  it("taxa com tendência", () => {
    expect(f(0.032, "down")).toBe("3.2% ↓ · last 7 days");
    expect(f(0.24, "up")).toBe("24% ↑ · last 7 days");
    expect(f(0.24, "flat")).toBe("24% · last 7 days");
    expect(f(0.24, null)).toBe("24% · last 7 days");
  });

  it("sem runs e sem dados", () => {
    expect(f(null, null)).toBe("no runs");
    expect(failureDetail(null, { period: "week" })).toBe("—");
  });
});
