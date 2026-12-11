import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { usageFixture } from "./fixtures";
import { PipelinePanel } from "./PipelinePanel";
import { ProjectCostPanel } from "./ProjectCostPanel";
import { TokenMixPanel } from "./TokenMixPanel";
import type { TokensJson } from "./types";

const SEM_CUSTO: TokensJson = { input: 0, output: 0, cache_write: 0, cache_read: 0, in: 0, total: 0, cost_usd: null };

function barra(nome: string | RegExp) {
  return screen.getByRole("img", { name: nome });
}

describe("ProjectCostPanel", () => {
  const renderiza = (rows = usageFixture.by_project, onSelect = vi.fn()) =>
    render(<ProjectCostPanel rows={rows} periodLabel="last 14 days" onSelect={onSelect} />);

  it("shows the title, subtitle, legend and rows", () => {
    renderiza();
    const painel = screen.getByRole("region", { name: "Cost by project and stage" });
    expect(
      within(painel).getByText("Estimated cost, last 14 days. Each bar splits the project’s cost by pipeline stage."),
    ).toBeInTheDocument();
    for (const t of ["Planning", "Implementation", "Review"]) expect(within(painel).getByText(t)).toBeInTheDocument();
    expect(within(painel).getByText("9 issues")).toBeInTheDocument();
    expect(within(painel).getByText("$168.40")).toBeInTheDocument();
    expect(within(painel).getByText("41%")).toBeInTheDocument();
    expect(within(painel).getByText("1 issue")).toBeInTheDocument();
  });

  it("scales the bars by the most expensive project", () => {
    renderiza();
    expect(barra(/^Atlas:/)).toHaveStyle({ width: "100%" });
    const mobile = barra(/^Mobile app:/);
    expect(parseFloat(mobile.style.width)).toBeCloseTo((22.3 / 168.4) * 100, 3);
  });

  it("selects the project from the name button", async () => {
    const onSelect = vi.fn();
    renderiza(usageFixture.by_project, onSelect);
    await userEvent.click(screen.getByRole("button", { name: "Filter by Atlas" }));
    expect(onSelect).toHaveBeenCalledWith("p-atlas");
  });

  it("shows 'No project' without a button when the issue has no project", () => {
    renderiza([{ ...usageFixture.by_project[0], project: null }]);
    expect(screen.getByText("No project")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("falls back to the id when the project has no name", () => {
    renderiza([{ ...usageFixture.by_project[0], project: { id: "p-xyz", name: null } }]);
    expect(screen.getByText("p-xyz")).toBeInTheDocument();
  });

  it("shows a dash and an empty bar when cost and share are unknown", () => {
    const { container } = renderiza([
      { project: { id: "p", name: "Codex only" }, issues: 2, cost: SEM_CUSTO, share: null, stages: {} },
    ]);
    expect(screen.getAllByText("—")).toHaveLength(2);
    expect(barra(/^Codex only/).querySelector("[data-tone]")).toBeNull();
    expect(container.textContent).not.toMatch(/NaN/);
  });
});

describe("PipelinePanel", () => {
  const renderiza = (note: string | null = "Failure analysis runs after a red test.") =>
    render(<PipelinePanel groups={usageFixture.by_kind} note={note} />);

  it("shows the groups, totals and sessions", () => {
    renderiza();
    const painel = screen.getByRole("region", { name: "Where in the pipeline" });
    expect(within(painel).getByText("Cost by session type, grouped by stage · $ · sessions")).toBeInTheDocument();
    expect(within(painel).getByText("$190.00")).toBeInTheDocument();
    expect(within(painel).getByText("Failure analysis")).toBeInTheDocument();
    expect(within(painel).getByText("$38.70")).toBeInTheDocument();
    expect(within(painel).getByText("· 34")).toBeInTheDocument();
  });

  it("scales the bars by the most expensive session type", () => {
    renderiza();
    expect(barra(/^Implementation: Implementation/)).toHaveStyle({ width: "100%" });
    const plan = barra(/^Planning: Planning/);
    expect(parseFloat(plan.style.width)).toBeCloseTo((49 / 92.4) * 100, 3);
  });

  it("shows the note only when there is one", () => {
    const { unmount } = renderiza();
    expect(screen.getByText("Failure analysis runs after a red test.")).toBeInTheDocument();
    unmount();
    renderiza(null);
    expect(screen.queryByText("Failure analysis runs after a red test.")).not.toBeInTheDocument();
  });

  it("shows the raw stage name for an unknown stage", () => {
    render(
      <PipelinePanel
        groups={[{ stage: "triage", cost: SEM_CUSTO, sessions: 1, kinds: [{ kind: "t", label: "Triage run", sessions: 1, cost: SEM_CUSTO }] }]}
        note={null}
      />,
    );
    expect(screen.getByText("triage")).toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });
});

describe("TokenMixPanel", () => {
  const renderiza = (rows = usageFixture.token_mix, note: string | null = "Most input comes from the cache.") =>
    render(<TokenMixPanel rows={rows} note={note} />);

  it("shows the title, legend and note", () => {
    renderiza();
    const painel = screen.getByRole("region", { name: "Token mix by stage" });
    expect(within(painel).getByText("Share of each stage’s tokens")).toBeInTheDocument();
    for (const t of ["Input", "Cache write", "Cache read", "Output"]) expect(within(painel).getByText(t)).toBeInTheDocument();
    expect(within(painel).getByText("Most input comes from the cache.")).toBeInTheDocument();
  });

  it("describes each bar and prints only shares from 10%", () => {
    renderiza();
    const b = barra("Planning: Input · 40 · 4%, Cache write · 180 · 18%, Cache read · 720 · 72%, Output · 60 · 6%");
    expect(within(b).getByText("18%")).toBeInTheDocument();
    expect(within(b).getByText("72%")).toBeInTheDocument();
    expect(within(b).queryByText("4%")).not.toBeInTheDocument();
    expect(within(b).queryByText("6%")).not.toBeInTheDocument();
  });

  it("lists cost, sessions and cost per session in a table", () => {
    renderiza();
    const tabela = screen.getByRole("table");
    for (const c of ["Stage", "Cost", "Sessions", "$ / session"])
      expect(within(tabela).getByRole("columnheader", { name: c })).toBeInTheDocument();
    const linha = within(tabela).getByRole("row", { name: /Planning/ });
    for (const v of ["$49.00", "24", "$2.04"]) expect(within(linha).getByText(v)).toBeInTheDocument();
  });

  it("handles a stage with no tokens and unknown cost", () => {
    const { container } = renderiza(
      [{ stage: "plan", tokens: SEM_CUSTO, sessions: 0, cost_per_session_usd: null }],
      null,
    );
    expect(container.textContent).not.toMatch(/NaN/);
    expect(barra(/^Planning/).querySelector("[data-tone]")).toBeNull();
    expect(screen.getAllByText("—").length).toBe(2);
  });
});
