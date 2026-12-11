import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MetaLine } from "./MetaLine";
import { PIPELINE_EXAMPLES } from "./pipelineExamples";

const pares = () => screen.getAllByRole("term").map((t) => `${t.textContent}: ${t.nextElementSibling?.textContent}`);

describe("MetaLine", () => {
  it.each([
    ["waiting", ["Branch: factory/COM-89", "Last test: checkout.test.ts exceeded 30s", "Pull request: Not opened", "Linear: Open in Linear ↗"]],
    ["running", ["Branch: factory/ATL-157", "Last test: not run yet", "Pull request: Not opened", "Linear: Open in Linear ↗"]],
    ["merged", ["Branch: factory/ATL-140", "Last test: passed", "Pull request: #42 merged ↗", "Linear: Open in Linear ↗"]],
    ["stopped", ["Branch: factory/COM-87", "Last test: 2 failing", "Pull request: Not opened", "Linear: Open in Linear ↗"]],
    ["failed", ["Branch: factory/INF-54", "Last test: not run", "Pull request: Not opened", "Linear: Open in Linear ↗"]],
    ["queued", ["Branch: not created yet", "Linear: Open in Linear ↗"]],
  ] as const)("%s", (state, esperado) => {
    render(<MetaLine issue={PIPELINE_EXAMPLES[state]} />);
    expect(pares()).toEqual(esperado);
  });

  const comTeste = (over: object) => ({
    ...PIPELINE_EXAMPLES.running,
    last_test: { status: "failed", failing_count: null, failure_summary: null, finished_at: null, ...over },
  });
  it.each([
    [{ status: "running" }, "running"],
    [{ status: "timeout" }, "timed out"],
    [{ status: "interrupted" }, "interrupted"],
    [{}, "failed"],
    [{ failure_summary: "a.test.ts failed\nstack…" }, "a.test.ts failed"],
  ])("last test %j -> %s", (over, texto) => {
    render(<MetaLine issue={comTeste(over)} />);
    expect(pares()).toContain(`Last test: ${texto}`);
  });

  it("links open in a new tab; without a Linear link the item goes away", () => {
    const { rerender } = render(<MetaLine issue={PIPELINE_EXAMPLES.merged} />);
    for (const link of screen.getAllByRole("link")) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
    rerender(<MetaLine issue={{ ...PIPELINE_EXAMPLES.running, links: { ...PIPELINE_EXAMPLES.running.links, linear: null } }} />);
    expect(screen.queryByText("Linear")).not.toBeInTheDocument();
  });

  it("merged sem branch e sem PR omite os dois itens", () => {
    render(<MetaLine issue={{ ...PIPELINE_EXAMPLES.merged, branch: null, pr: null, last_test: null }} />);
    expect(pares()).toEqual(["Last test: not run", "Linear: Open in Linear ↗"]);
  });

  it("PR without a number or URL", () => {
    render(<MetaLine issue={{ ...PIPELINE_EXAMPLES.merged, pr: { number: null, url: null, state: "open" }, links: { ...PIPELINE_EXAMPLES.merged.links, pr: null } }} />);
    expect(pares()).toContain("Pull request: open");
  });
});
