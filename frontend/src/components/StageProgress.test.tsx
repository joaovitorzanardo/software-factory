import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PIPELINE_EXAMPLES } from "./pipelineExamples";
import { StageProgress } from "./StageProgress";

const tons = (c: HTMLElement) => [...c.querySelectorAll("[data-tone]")].map((e) => e.getAttribute("data-tone"));

describe("StageProgress", () => {
  it.each([
    ["waiting", ["success", "attention", "pending", "pending"]],
    ["running", ["success", "running", "pending", "pending"]],
    ["merged", ["success", "success", "success", "success"]],
    ["stopped", ["success", "neutral", "pending", "pending"]],
    ["failed", ["success", "danger", "pending", "pending"]],
    ["queued", ["pending", "pending", "pending", "pending"]],
  ] as const)("%s", (state, esperado) => {
    const { container } = render(<StageProgress steps={PIPELINE_EXAMPLES[state].steps} state={state} />);
    expect(tons(container)).toEqual(esperado);
  });

  it("delivered without a run is all green", () => {
    const { container } = render(<StageProgress steps={PIPELINE_EXAMPLES.queued.steps} state="merged" />);
    expect(tons(container)).toEqual(["success", "success", "success", "success"]);
  });

  it("has an accessible name", () => {
    render(<StageProgress steps={PIPELINE_EXAMPLES.waiting.steps} state="waiting" />);
    expect(screen.getByRole("img")).toHaveAccessibleName("Planning done, Implementation waiting, Review not started, Done not started");
  });
});
