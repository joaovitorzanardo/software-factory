import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StageLabel } from "./StageLabel";

describe("StageLabel", () => {
  it.each([
    ["plan", "Planning"],
    ["implement", "Implementation"],
    ["review", "Review"],
    ["queued", "Queued"],
    ["done", "Done"],
  ])("%s -> %s", (stage, texto) => {
    const { container } = render(<StageLabel stage={stage} />);
    expect(screen.getByText(texto)).toBeInTheDocument();
    expect(container.querySelector(`[data-stage="${stage}"]`)).not.toBeNull();
  });

  it.each([[null], ["x"]])("renders nothing for %s", (stage) => {
    const { container } = render(<StageLabel stage={stage} />);
    expect(container).toBeEmptyDOMElement();
  });
});
