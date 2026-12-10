import { describe, expect, it } from "vitest";
import type { PipelineStep } from "../api/types";
import { displaySteps, hasDetailTone, isCurrentStep, semExecucao, stateTone, stepDetail, stepTone, type DetailContext } from "./pipeline";

const NOW = new Date("2026-12-10T12:00:00Z");
const step = (over: Partial<PipelineStep> = {}): PipelineStep => ({
  stage: "implement", status: "done", duration_s: 108, attempt: null, attempt_limit: 5, started_at: null, finished_at: null, ...over,
});
const uso = (total: number, round: number | null = null) => ({ tokens: { total, cost_usd: null }, round });
const STAGES = { plan: uso(46200), implement: uso(0), review: uso(9000, 2) };
const detalhe = (s: PipelineStep, ctx: Partial<DetailContext> = {}, steps = [s]) =>
  stepDetail(s, steps, { state: "running", now: NOW, ...ctx });

describe("pipeline", () => {
  it.each([["running", "running"], ["waiting", "attention"], ["failed", "danger"], ["merged", "success"], ["stopped", "neutral"], ["queued", "neutral"]] as const)(
    "stateTone %s -> %s", (s, t) => expect(stateTone(s)).toBe(t));
  it.each([["done", "success"], ["running", "running"], ["waiting", "attention"], ["failed", "danger"], ["stopped", "neutral"], ["not_started", "pending"]] as const)(
    "stepTone %s -> %s", (s, t) => expect(stepTone(s)).toBe(t));

  it("merged turns every step done, other states keep them", () => {
    const steps = [step({ stage: "plan" }), step({ status: "not_started" })];
    expect(displaySteps(steps, "merged").map((s) => s.status)).toEqual(["done", "done"]);
    expect(displaySteps(steps, "running")).toEqual(steps);
  });

  it("detail of a finished step", () => {
    expect(detalhe(step())).toBe("1m 48s");
    expect(detalhe(step({ stage: "plan" }), { stages: STAGES })).toBe("1m 48s · 46.2K tokens");
    expect(detalhe(step(), { stages: STAGES })).toBe("1m 48s"); // 0 tokens não aparece
    expect(detalhe(step({ stage: "review", duration_s: 372 }), { stages: STAGES })).toBe("6m 12s · 2 rounds");
    expect(detalhe(step({ stage: "review" }), { stages: { ...STAGES, review: uso(9000, 1) } })).toBe("1m 48s · 9.0K tokens");
    expect(detalhe(step({ duration_s: null }), { stages: STAGES })).toBeNull();
  });
  it("detail of the current step", () => {
    expect(detalhe(step({ status: "running", duration_s: 250 }))).toBe("running · 4m 10s");
    expect(detalhe(step({ status: "running", duration_s: 250, attempt: 0 }))).toBe("running · 4m 10s");
    expect(detalhe(step({ status: "running", duration_s: 164, attempt: 3 }))).toBe("attempt 3/5 · 2m 44s");
    expect(detalhe(step({ status: "waiting" }))).toBe("waiting for answer");
    expect(detalhe(step({ status: "failed", duration_s: 362 }))).toBe("failed after 6m 02s");
    expect(detalhe(step({ status: "failed", duration_s: null }))).toBe("failed");
    expect(detalhe(step({ status: "stopped", finished_at: "2026-12-07T12:00:00Z" }))).toBe("stopped 3d ago");
    expect(detalhe(step({ status: "stopped" }))).toBe("stopped");
  });
  it("not started: only the first one of a queued issue waits", () => {
    const steps = [step({ stage: "plan", status: "not_started" }), step({ status: "not_started" })];
    const ctx = { state: "queued" };
    expect(steps.map((s) => detalhe(s, ctx, steps))).toEqual(["waiting", "not started"]);
    expect(detalhe(steps[0], { state: "running" }, steps)).toBe("not started");
  });
  it("done step", () => {
    const done = step({ stage: "done", status: "not_started", duration_s: null });
    expect(detalhe(done)).toBe("squash merge");
    expect(detalhe(done, { state: "queued" })).toBe("squash merge");
    expect(detalhe({ ...done, status: "done" }, { state: "merged", outcome: "merged" })).toBe("squash merged");
    expect(detalhe({ ...done, status: "done" }, { state: "merged", outcome: "delivered" })).toBeNull();
  });

  it("isCurrentStep e hasDetailTone", () => {
    const todos = ["done", "running", "waiting", "failed", "stopped", "not_started"] as const;
    expect(todos.filter((t) => isCurrentStep(step({ stage: "implement", status: t }), "implement"))).toEqual(["running", "waiting", "failed", "stopped"]);
    expect(isCurrentStep(step({ stage: "implement", status: "stopped" }), "plan")).toBe(false);
    expect(isCurrentStep(step({ stage: "plan", status: "running" }), null)).toBe(false);
    expect(todos.filter(hasDetailTone)).toEqual(["running", "waiting", "failed"]);
  });

  it("semExecucao: estados que não vão mais rodar", () => {
    expect(["failed", "stopped", "merged", "running", "waiting", "queued", null].map(semExecucao)).toEqual([true, true, true, false, false, false, false]);
  });
});
