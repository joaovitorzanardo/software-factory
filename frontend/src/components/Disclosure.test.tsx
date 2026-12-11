import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Disclosure } from "./Disclosure";

describe("Disclosure", () => {
  it("mostra aria-expanded conforme open", () => {
    const { rerender } = render(<Disclosure open={false} onToggle={() => {}} label="Expand ATL-157" />);
    expect(screen.getByRole("button", { name: "Expand ATL-157" })).toHaveAttribute("aria-expanded", "false");
    rerender(<Disclosure open onToggle={() => {}} label="Expand ATL-157" />);
    expect(screen.getByRole("button", { name: "Expand ATL-157" })).toHaveAttribute("aria-expanded", "true");
  });

  it("chama onToggle uma vez e não propaga o clique", () => {
    const onToggle = vi.fn();
    const pai = vi.fn();
    render(
      <div onClick={pai}>
        <Disclosure open={false} onToggle={onToggle} label="Expand ATL-157" />
      </div>,
    );
    fireEvent.click(screen.getByRole("button"));
    expect(onToggle).toHaveBeenCalledTimes(1);
    expect(pai).not.toHaveBeenCalled();
  });
});
