import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PIPELINE_EXAMPLES } from "./pipelineExamples";
import { StateBlock } from "./StateBlock";

const linhas = (c: HTMLElement) => [...c.querySelectorAll("p")].map((p) => p.textContent);

describe("StateBlock", () => {
  it.each([
    ["waiting", "attention", ["The analysis needs a decision", "Retry with a mocked payment gateway, or fix the real 30s timeout?"]],
    ["running", "running", ["Working now", "Claude is implementing the plan (implement_plan)."]],
    ["merged", "success", ["Merged", "Squash merged into main · PR #42."]],
    ["stopped", "neutral", ["Stopped", "The issue was paused in Linear.", "Move it back to To Do to resume from the last checkpoint."]],
    ["failed", "danger", ["The execution failed", "clone_branch failed: remote branch factory/INF-54 not found.", "Move the issue back to In Progress to retry."]],
    ["queued", "neutral", ["Blocked", "Waiting for ATL-131 to be done.", "Planning starts automatically when it is."]],
  ] as const)("%s", (state, tom, esperado) => {
    const { container } = render(<StateBlock issue={PIPELINE_EXAMPLES[state]} />);
    expect(linhas(container)).toEqual(esperado);
    expect(container.firstElementChild).toHaveAttribute("data-tone", tom);
  });

  it.each([
    ["waiting", "Waiting for answer"],
    ["running", "Working now"],
    ["merged", "Merged"],
    ["stopped", "Stopped"],
    ["failed", "The execution failed"],
    ["queued", "Blocked"],
  ])("%s without API texts shows only the title", (state, titulo) => {
    const { container } = render(<StateBlock issue={{ state, status_block: null, question: null, failure: null }} />);
    expect(linhas(container)).toEqual([titulo]);
  });

  it.each(["idle", "legacy", null])("renders nothing for %s", (state) => {
    const { container } = render(<StateBlock issue={{ ...PIPELINE_EXAMPLES.running, state }} />);
    expect(container).toBeEmptyDOMElement();
  });
});
