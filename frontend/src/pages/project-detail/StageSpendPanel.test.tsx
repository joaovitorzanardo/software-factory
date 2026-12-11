import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StageSpendPanel } from "./StageSpendPanel";
import type { StageSpend } from "./types";

const stages: StageSpend[] = [
  { stage: "plan", time_median_s: 840, cost_median_usd: 0.21, cost_share: 0.15 },
  { stage: "implement", time_median_s: 7560, cost_median_usd: 0.86, cost_share: 0.61 },
  { stage: "review", time_median_s: 3120, cost_median_usd: 0.35, cost_share: 0.24 },
];

describe("StageSpendPanel", () => {
  it("mostra título, subtítulo e as três etapas", () => {
    render(<StageSpendPanel stages={stages} />);
    expect(screen.getByRole("heading", { name: "Where time and money go" })).toBeInTheDocument();
    expect(screen.getByText("Median per merged issue · share of total cost")).toBeInTheDocument();
    for (const [nome, texto] of [
      ["Planning", "14m · $0.21 · 15%"],
      ["Implementation", "2h 06m · $0.86 · 61%"],
      ["Review", "52m · $0.35 · 24%"],
    ]) {
      expect(screen.getByText(nome)).toBeInTheDocument();
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
  });

  it("a barra leva etapa, largura e rótulo", () => {
    render(<StageSpendPanel stages={stages} />);
    const barras = screen.getAllByRole("img");
    expect(barras.map((b) => b.getAttribute("data-stage"))).toEqual(["plan", "implement", "review"]);
    expect(barras.map((b) => b.style.width)).toEqual(["15%", "61%", "24%"]);
    expect(screen.getByRole("img", { name: "Planning: 15% of total cost" })).toBe(barras[0]);
  });

  it("cost_share nulo: largura 0% e traços", () => {
    render(<StageSpendPanel stages={[{ stage: "plan", time_median_s: null, cost_median_usd: null, cost_share: null }]} />);
    expect(screen.getByText("— · — · —")).toBeInTheDocument();
    expect(screen.getByRole("img").style.width).toBe("0%");
  });
});
