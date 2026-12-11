import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Sparkline } from "./Sparkline";

function serie(...custos: (number | null)[]) {
  return custos.map((cost_usd, i) => ({ date: `2026-12-${String(5 + i).padStart(2, "0")}`, cost_usd }));
}

describe("Sparkline", () => {
  it("desenha linha, área e ponto final", () => {
    const { container } = render(<Sparkline series={serie(0, 1, 2, 3, 4, 5, 6)} />);
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelectorAll("path")).toHaveLength(2);
    expect(container.querySelectorAll("circle")).toHaveLength(1);
  });

  it.each([[[0, 0, 0, 0, 0, 0, 0]], [[null, 1, null, 2, null, null, null]]])("sem NaN: %j", (custos) => {
    const { container } = render(<Sparkline series={serie(...custos)} />);
    expect(container.querySelectorAll("path")).toHaveLength(2);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("dia nulo mantém a posição x pelo índice", () => {
    const { container } = render(<Sparkline series={serie(null, 1, null, 2, null, null, null)} />);
    expect(container.querySelector("circle")).toHaveAttribute("cx", "42");
  });

  it("menos de dois custos conhecidos não desenha nada", () => {
    const { container } = render(<Sparkline series={serie(null, null, null, 3, null, null, null)} />);
    expect(container).toBeEmptyDOMElement();
  });
});
