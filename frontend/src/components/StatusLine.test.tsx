import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusLine } from "./StatusLine";

describe("StatusLine", () => {
  it.each([
    ["running", "Running", "running"],
    ["waiting", "Waiting for answer", "attention"],
    ["failed", "Failed", "danger"],
    ["merged", "Merged", "success"],
    ["stopped", "Stopped", "neutral"],
    ["queued", "Queued", "neutral"],
  ] as const)("%s", (state, texto, tom) => {
    const { container } = render(<StatusLine state={state} />);
    expect(screen.getByText(texto).closest("[data-tone]")).toHaveAttribute("data-tone", tom);
    expect(container.querySelectorAll("[data-glyph]")).toHaveLength(tom === "neutral" ? 0 : 1);
  });

  it.each(["idle", "legacy", null])("renders nothing for %s", (state) => {
    const { container } = render(<StatusLine state={state} />);
    expect(container).toBeEmptyDOMElement();
  });
});
