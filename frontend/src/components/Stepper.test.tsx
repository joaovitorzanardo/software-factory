import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PIPELINE_EXAMPLES, PIPELINE_NOW } from "./pipelineExamples";
import { Stepper } from "./Stepper";

const textos = () => screen.getAllByRole("listitem").map((i) => i.textContent);
const nos = (c: HTMLElement) => [...c.querySelectorAll("[data-node]")].map((e) => e.getAttribute("data-node"));

describe("Stepper", () => {
  it.each([
    ["waiting", ["Planning1m 48s · 46.2K tokens", "Implementationwaiting for answer", "Reviewnot started", "Donesquash merge"], ["done", "waiting", "not_started", "not_started"]],
    ["running", ["Planning1m 12s · 38.1K tokens", "Implementationrunning · 4m 10s", "Reviewnot started", "Donesquash merge"], ["done", "running", "not_started", "not_started"]],
    ["merged", ["Planning2m 03s", "Implementation18m 40s", "Review6m 12s · 2 rounds", "Donesquash merged"], ["done", "done", "done", "done"]],
    ["stopped", ["Planning1m 30s", "Implementationstopped 3d ago", "Reviewnot started", "Donesquash merge"], ["done", "stopped", "not_started", "not_started"]],
    ["failed", ["Planning1m 05s", "Implementationfailed after 6m 02s", "Reviewnot started", "Donesquash merge"], ["done", "failed", "not_started", "not_started"]],
    ["queued", ["Planningwaiting", "Implementationnot started", "Reviewnot started", "Donesquash merge"], ["not_started", "not_started", "not_started", "not_started"]],
  ] as const)("%s", (state, esperado, status) => {
    const { container } = render(<Stepper issue={PIPELINE_EXAMPLES[state]} now={PIPELINE_NOW} />);
    expect(textos()).toEqual(esperado);
    expect(nos(container)).toEqual(status);
  });

  it("the line after a finished step is green", () => {
    const { container } = render(<Stepper issue={PIPELINE_EXAMPLES.waiting} now={PIPELINE_NOW} />);
    expect([...container.querySelectorAll("[data-connector]")].map((e) => e.getAttribute("data-connector"))).toEqual(["done", "pending", "pending"]);
  });

  it("marks the current step", () => {
    render(<Stepper issue={PIPELINE_EXAMPLES.failed} now={PIPELINE_NOW} />);
    expect(screen.getAllByRole("listitem")[1]).toHaveAttribute("aria-current", "step");
    expect(screen.getAllByRole("listitem")[0]).not.toHaveAttribute("aria-current");
  });

  it("com a issue reiniciada, só a etapa da issue é a atual", () => {
    const base = PIPELINE_EXAMPLES.running;
    const steps = base.steps.map((s) => (s.stage === "plan" ? { ...s, status: "running" as const } : s.stage === "implement" ? { ...s, status: "stopped" as const } : s));
    render(<Stepper issue={{ ...base, stage: "plan", steps }} now={PIPELINE_NOW} />);
    expect(screen.getAllByRole("listitem").map((i) => i.hasAttribute("aria-current"))).toEqual([true, false, false, false]);
  });

  it("delivered without a run shows no 'not started'", () => {
    const issue = { ...PIPELINE_EXAMPLES.queued, state: "merged", status_block: { ...PIPELINE_EXAMPLES.queued.status_block!, outcome: "delivered" } };
    const { container } = render(<Stepper issue={issue} now={PIPELINE_NOW} />);
    expect(textos()).toEqual(["Planning", "Implementation", "Review", "Done"]);
    expect(nos(container)).toEqual(["done", "done", "done", "done"]);
  });

  it("só o detalhe de etapa ativa tem tom", () => {
    render(<Stepper issue={PIPELINE_EXAMPLES.running} now={PIPELINE_NOW} />);
    expect(screen.getByText("running · 4m 10s")).toHaveAttribute("data-tone", "running");
    expect(screen.getByText("1m 12s · 38.1K tokens")).not.toHaveAttribute("data-tone");
  });
});
