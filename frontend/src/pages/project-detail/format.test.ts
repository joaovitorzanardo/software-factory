import { describe, expect, it } from "vitest";
import {
  costDelta, countDelta, formatRate, formatSince, formatSpan, headerMeta, inTodoLabel,
  linkText, pointsDelta, spanDelta, stageSpendText, upNextMeta, upNextSubtitle,
} from "./format";
import type { ProjectHeader, UpNextItem } from "./types";

const HEADER: ProjectHeader = {
  id: "atlas", name: "Atlas", prefix: "ATL", url: null, repo: null, default_branch: null,
  done: { merged: 0, since: null }, running: null, repo_url: null,
};
const BLOCKER_148 = { identifier: "ATL-148", title: "Base", state: "Todo", url: null };
const ITEM: UpNextItem = {
  identifier: "ATL-150", title: "Algo", url: null, type: "Feature",
  priority: { value: 1, label: "Urgent" }, todo_since: null, in_todo_s: 2 * 86400 + 60, blocked_by: [],
};

describe("formatSpan", () => {
  it("formata durações curtas", () => {
    expect(formatSpan(840)).toBe("14m");
    expect(formatSpan(7560)).toBe("2h 06m");
    expect(formatSpan(11520)).toBe("3h 12m");
    expect(formatSpan(45)).toBe("45s");
    expect(formatSpan(null)).toBe("—");
    expect(formatSpan(Number.NaN)).toBe("—");
  });
});

describe("formatSince", () => {
  it("usa mês curto e dia em UTC", () => {
    expect(formatSince("2026-09-03T10:00:00Z")).toBe("Sep 3");
  });
});

describe("headerMeta", () => {
  it("monta a linha do cabeçalho e omite nulos", () => {
    expect(headerMeta({ ...HEADER, prefix: "ATL", repo: "acme/atlas", default_branch: "main", done: { merged: 42, since: "2026-09-03T00:00:00Z" } }))
      .toEqual(["Linear project ATL", "Repo acme/atlas", "Default branch main", "42 issues done by the factory since Sep 3"]);
    expect(headerMeta({ ...HEADER, prefix: null, repo: null, default_branch: null, done: { merged: 0, since: null } })).toEqual([]);
    expect(headerMeta({ ...HEADER, done: { merged: 1, since: "2026-09-03T00:00:00Z" } })).toContain("1 issue done by the factory since Sep 3");
  });
});

describe("deltas", () => {
  it("countDelta", () => {
    expect(countDelta({ current: 18, previous: 14 })).toEqual({ detail: "+4 vs previous 14 days" });
    expect(countDelta({ current: 5, previous: 7 })).toEqual({ detail: "−2 vs previous 14 days" });
    expect(countDelta({ current: 3, previous: 3 })).toEqual({ detail: "Same as previous 14 days" });
    expect(countDelta({ current: 3, previous: null })).toEqual({});
  });
  it("spanDelta", () => {
    expect(spanDelta({ current: 11520, previous: 14700 })).toEqual({ detail: "53m vs previous 14 days", trend: "down" });
    expect(spanDelta({ current: 900, previous: 840 })).toEqual({ detail: "1m vs previous 14 days", trend: "up" });
    expect(spanDelta({ current: 900, previous: 900 })).toEqual({ detail: "Same as previous 14 days" });
    expect(spanDelta({ current: null, previous: 900 })).toEqual({});
  });
  it("pointsDelta", () => {
    expect(pointsDelta({ current: 0.72, previous: 0.64 })).toEqual({ detail: "+8 pp vs previous 14 days" });
    expect(pointsDelta({ current: 0.5, previous: 0.6 })).toEqual({ detail: "−10 pp vs previous 14 days" });
    expect(pointsDelta({ current: 0.501, previous: 0.5 })).toEqual({ detail: "Same as previous 14 days" });
    expect(pointsDelta({ current: 0.5, previous: null })).toEqual({});
  });
  it("costDelta", () => {
    expect(costDelta({ current: 1.42, previous: 1.6 })).toEqual({ detail: "−$0.18 vs previous 14 days" });
    expect(costDelta({ current: 2, previous: 1.5 })).toEqual({ detail: "+$0.50 vs previous 14 days" });
    expect(costDelta({ current: 2, previous: 2 })).toEqual({ detail: "Same as previous 14 days" });
    expect(costDelta({ current: null, previous: 2 })).toEqual({});
  });
});

describe("formatRate", () => {
  it("vira porcentagem inteira", () => {
    expect(formatRate(0.72)).toBe("72%");
    expect(formatRate(null)).toBe("—");
  });
});

describe("inTodoLabel", () => {
  it("trunca para a maior unidade", () => {
    expect(inTodoLabel(2 * 86400 + 5)).toBe("2d");
    expect(inTodoLabel(5 * 3600)).toBe("5h");
    expect(inTodoLabel(7 * 60)).toBe("7m");
    expect(inTodoLabel(30)).toBe("just now");
  });
});

describe("upNextMeta", () => {
  it("monta tipo, prioridade e tempo ou bloqueio", () => {
    expect(upNextMeta(ITEM)).toBe("Feature · Urgent · in To Do for 2d");
    expect(upNextMeta({ ...ITEM, priority: { value: 3, label: "Medium" }, blocked_by: [BLOCKER_148] })).toBe("Feature · Medium · waits for ATL-148");
    expect(upNextMeta({ ...ITEM, blocked_by: [BLOCKER_148, { ...BLOCKER_148, identifier: "ATL-150" }] })).toBe("Feature · Urgent · waits for ATL-148, ATL-150");
    expect(upNextMeta({ ...ITEM, priority: { value: 0, label: null } })).toBe("Feature · in To Do for 2d");
  });
});

describe("upNextSubtitle", () => {
  it("com e sem total", () => {
    expect(upNextSubtitle(5, 12)).toBe("Next 5 of 12 issues in To Do · ordered by Linear priority, then created date");
    expect(upNextSubtitle(1, null)).toBe("Next 1 issue in To Do · ordered by Linear priority, then created date");
    expect(upNextSubtitle(5, null)).toBe("Next 5 issues in To Do · ordered by Linear priority, then created date");
    expect(upNextSubtitle(1, 1)).toBe("Next 1 of 1 issue in To Do · ordered by Linear priority, then created date");
  });
});

describe("stageSpendText", () => {
  it("junta tempo, custo e parcela", () => {
    expect(stageSpendText({ stage: "plan", time_median_s: 840, cost_median_usd: 0.21, cost_share: 0.15 })).toBe("14m · $0.21 · 15%");
    expect(stageSpendText({ stage: "review", time_median_s: null, cost_median_usd: null, cost_share: null })).toBe("— · — · —");
  });
});

describe("linkText", () => {
  it("tira o protocolo", () => {
    expect(linkText("https://github.com/acme/atlas")).toBe("github.com/acme/atlas");
    expect(linkText("https://github.com/acme/atlas/")).toBe("github.com/acme/atlas");
  });
});
