import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PerformanceCards } from "./PerformanceCards";
import type { Performance } from "./types";

const dados: Performance = {
  merged: { current: 18, previous: 14 },
  cycle_time_median_s: { current: 11520, previous: 14700 },
  first_pass_green: { current: 0.72, previous: 0.64 },
  human_interventions: { current: 5, previous: 7 },
  cost_per_merged_usd: { current: 1.42, previous: 1.6 },
};

const vazio = { current: null, previous: null };

describe("PerformanceCards", () => {
  it("mostra o subtítulo e os rótulos na ordem", () => {
    const { container } = render(<PerformanceCards performance={dados} />);
    expect(screen.getByRole("heading", { level: 2, name: "Performance" })).toBeInTheDocument();
    expect(screen.getByText("Last 14 days · compared with the 14 days before")).toBeInTheDocument();
    const texto = container.textContent ?? "";
    const rotulos = ["Merged issues", "Median cycle time", "First-pass green", "Human interventions", "Cost per merged issue"];
    const posicoes = rotulos.map((r) => texto.indexOf(r));
    expect(posicoes.every((p) => p >= 0)).toBe(true);
    expect([...posicoes].sort((a, b) => a - b)).toEqual(posicoes);
  });

  it("mostra valores e comparativos", () => {
    render(<PerformanceCards performance={dados} />);
    for (const t of [
      "18", "+4 vs previous 14 days",
      "3h 12m", "↓ 53m vs previous 14 days",
      "72%", "+8 pp vs previous 14 days",
      "5", "−2 vs previous 14 days",
      "$1.42", "−$0.18 vs previous 14 days",
    ]) {
      expect(screen.getByText(t)).toBeInTheDocument();
    }
  });

  it("mostra traço e sem comparativo quando tudo é nulo", () => {
    render(
      <PerformanceCards
        performance={{ merged: vazio, cycle_time_median_s: vazio, first_pass_green: vazio, human_interventions: vazio, cost_per_merged_usd: vazio }}
      />,
    );
    expect(screen.getAllByText("—")).toHaveLength(5);
    expect(screen.queryByText(/vs previous/)).toBeNull();
  });
});
