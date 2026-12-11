import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { ProjectCard } from "./ProjectCard";
import type { ProjectCardData } from "./types";

const now = new Date("2026-12-11T12:00:00Z");

const base: ProjectCardData = {
  id: "p 1",
  name: "Atlas",
  prefix: "ATL",
  description: "Workspace access and core platform.",
  tokens: { total: 12_400_000, cost_usd: 120 },
  cost_series: [5, 6, 7, 8, 9, 10, 11].map((d, i) => ({ date: `2026-12-${String(d).padStart(2, "0")}`, cost_usd: i + 1 })),
  cost_7d_usd: 86.4,
  executions: { total: 624, completed: 596 },
  failures: { count: 20, rate: 0.032, previous_rate: 0.04, trend: "down" },
  running: 1,
  queued: 12,
  needs_you: false,
  last_activity: { identifier: "ATL-142", title: "Add workspace permissions", state: "running", at: "2026-12-11T11:58:00Z" },
};

function renderCard(project: Partial<ProjectCardData> = {}) {
  return render(
    <MemoryRouter>
      <ProjectCard project={{ ...base, ...project }} period={{ period: "week" }} now={now} />
    </MemoryRouter>,
  );
}

describe("ProjectCard", () => {
  it("mostra as quatro métricas", () => {
    renderCard();
    for (const t of ["Atlas", "ATL", "12.40M", "$86.40", "624", "596 completed", "20", "3.2% ↓ · last 7 days", "12 queued", "Running", "2m ago"])
      expect(screen.getByText(t)).toBeInTheDocument();
  });

  it("links", () => {
    renderCard();
    expect(screen.getByRole("link", { name: "Open project → Atlas" })).toHaveAttribute("href", "/projects/p%201");
    expect(screen.getByRole("link", { name: "ATL-142 · Add workspace permissions" })).toHaveAttribute("href", "/executions/ATL-142");
  });

  it("Needs you só com pergunta aberta", () => {
    const { unmount } = renderCard();
    expect(screen.queryByText("Needs you")).not.toBeInTheDocument();
    unmount();
    renderCard({ needs_you: true });
    expect(screen.getByText("Needs you")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Needs you/ })).not.toBeInTheDocument();
  });

  it("falha subindo fica em vermelho", () => {
    const { unmount } = renderCard({ failures: { count: 14, rate: 0.24, previous_rate: 0.1, trend: "up" } });
    expect(screen.getByText("24% ↑ · last 7 days")).toHaveAttribute("data-trend", "up");
    unmount();
    renderCard();
    expect(screen.getByText("3.2% ↓ · last 7 days")).not.toHaveAttribute("data-trend");
  });

  it("dados nulos", () => {
    const { container } = renderCard({
      prefix: null,
      description: null,
      failures: null,
      running: null,
      queued: null,
      cost_7d_usd: null,
      cost_series: [],
      last_activity: null,
    });
    expect(screen.getByText("No activity yet")).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/null|undefined|NaN/);
    const falhas = screen.getByText("Failed runs").parentElement!;
    const rodando = screen.getByText("Running now").parentElement!;
    expect(falhas).toHaveTextContent("Failed runs——");
    expect(rodando).toHaveTextContent("Running now——");
  });
});
