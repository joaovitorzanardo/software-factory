import { describe, expect, it } from "vitest";
import { formatClock, formatMultiple, formatShare, periodText, plural, stageName, tokensText, validCost } from "./usageFormat";

describe("usageFormat", () => {
  it("formata a fatia", () => {
    expect(formatShare(0.408)).toBe("41%");
    expect(formatShare(null)).toBe("—");
    expect(formatShare(NaN)).toBe("—");
  });

  it("formata o múltiplo da mediana", () => {
    expect(formatMultiple(4.14)).toBe("4.1×");
  });

  it("formata a hora local e trata data inválida", () => {
    expect(formatClock("2026-12-11T14:30:00+00:00")).toBe("14:30");
    expect(formatClock("x")).toBe("—");
  });

  it("pluraliza", () => {
    expect(plural(1, "issue")).toBe("1 issue");
    expect(plural(9, "issue")).toBe("9 issues");
    expect(plural(0, "issue")).toBe("0 issues");
    expect(plural(2, "match", "matches")).toBe("2 matches");
  });

  it("abrevia tokens", () => {
    expect(tokensText(24_800_000)).toBe("24.8M tokens");
    expect(tokensText(0)).toBe("0 tokens");
    expect(tokensText(NaN)).toBe("0 tokens");
    expect(tokensText(1500)).toBe("1.5K tokens");
    expect(tokensText(420)).toBe("420 tokens");
  });

  it("traduz a etapa e mantém a desconhecida", () => {
    expect(stageName("plan")).toBe("Planning");
    expect(stageName("deploy")).toBe("deploy");
  });

  it("descreve o período", () => {
    expect(periodText({ period: "today" })).toBe("today");
    expect(periodText({ period: "week" })).toBe("this week");
    expect(periodText({ period: "14d" })).toBe("last 14 days");
    expect(periodText({ period: "30d" })).toBe("last 30 days");
    expect(periodText({ period: "range", from: "2026-12-01", to: "2026-12-07" })).toBe("Dec 1 – Dec 7");
  });
});

describe("validCost", () => {
  it("accepts only finite positive numbers", () => {
    expect([1.5, 0, -1, NaN, Infinity, null, undefined].map(validCost)).toEqual([true, false, false, false, false, false, false]);
  });
});
