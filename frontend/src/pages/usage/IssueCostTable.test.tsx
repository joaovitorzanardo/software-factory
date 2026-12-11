import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { issuesFixture } from "./fixtures";
import { IssueCostTable } from "./IssueCostTable";
import type { UsageIssuesResponse } from "./types";

// Mostra o caminho e quantas navegações aconteceram (cada uma muda a `key`).
function Caminho() {
  const { pathname, key } = useLocation();
  const chaves = useRef(new Set<string>());
  chaves.current.add(key);
  return (
    <>
      <output data-testid="caminho">{pathname}</output>
      <output data-testid="paginas">{chaves.current.size}</output>
    </>
  );
}

function renderiza(data: UsageIssuesResponse = issuesFixture) {
  return render(
    <MemoryRouter initialEntries={["/usage"]}>
      <IssueCostTable data={data} periodLabel="last 14 days" />
      <Caminho />
    </MemoryRouter>,
  );
}

const linha = (id: string) => screen.getByText(id).closest("tr") as HTMLElement;

describe("IssueCostTable", () => {
  it("shows the title, count, period and the link to all issues", () => {
    renderiza();
    const tabela = screen.getByRole("region", { name: "Issues by cost" });
    expect(within(tabela).getByRole("heading", { name: "Issues by cost" })).toBeInTheDocument();
    expect(within(tabela).getByText("2 of 24 · last 14 days")).toBeInTheDocument();
    expect(within(tabela).getByRole("link", { name: "View all issues →" })).toHaveAttribute("href", "/executions");
  });

  it("lists the columns in order", () => {
    renderiza();
    const colunas = screen.getAllByRole("columnheader").map((c) => c.textContent);
    expect(colunas).toEqual([
      "Issue",
      "Cost by stage",
      "Cost",
      "Sessions",
      "Rounds",
      "Fixes",
      "Questions",
      "What drove the cost",
    ]);
  });

  it("shows the numbers, the outlier and the drivers of each issue", () => {
    renderiza();
    const atl = within(linha("ATL-142"));
    expect(atl.getByText("Add workspace permissions")).toBeInTheDocument();
    expect(atl.getByText("$58.40").closest("td")).toHaveAttribute("data-outlier", "true");
    expect(atl.getByText("4.1× median")).toBeInTheDocument();
    for (const n of ["41", "3", "6", "2"]) expect(atl.getByText(n)).toBeInTheDocument();
    expect(atl.getByText("5 red-test fix attempts; 3 review rounds")).toBeInTheDocument();
    const com = within(linha("COM-94"));
    expect(com.getByText("$15.60").closest("td")).toHaveAttribute("data-outlier", "false");
    expect(com.queryByText(/× median/)).not.toBeInTheDocument();
  });

  it("scales the bars by the most expensive visible issue", () => {
    renderiza();
    expect(within(linha("ATL-142")).getByRole("img")).toHaveStyle({ width: "100%" });
    expect(within(linha("COM-94")).getByRole("img")).toHaveStyle({ width: `${(15.6 / 58.4) * 100}%` });
  });

  it("opens the execution when the row is clicked, with one history entry", async () => {
    renderiza();
    await userEvent.click(within(linha("ATL-142")).getByText("41"));
    expect(screen.getByTestId("caminho")).toHaveTextContent("/executions/ATL-142");
    expect(screen.getByTestId("paginas")).toHaveTextContent("2");
  });

  it("opens the execution from the identifier link without navigating twice", async () => {
    renderiza();
    await userEvent.click(screen.getByRole("link", { name: /ATL-142/ }));
    expect(screen.getByTestId("caminho")).toHaveTextContent("/executions/ATL-142");
    expect(screen.getByTestId("paginas")).toHaveTextContent("2");
  });

  it("puts identifier and title in one link", () => {
    renderiza();
    expect(screen.getByRole("link", { name: "ATL-142 Add workspace permissions" })).toHaveAttribute("href", "/executions/ATL-142");
  });

  it("handles an issue without title, cost or drivers", () => {
    const base = issuesFixture.items[0];
    renderiza({
      ...issuesFixture,
      items: [
        {
          ...base,
          title: null,
          url: null,
          project: null,
          cost: { ...base.cost, cost_usd: null },
          stages: { plan: { ...base.cost, cost_usd: null } },
          median_multiple: null,
          outlier: false,
          drivers: [],
        },
      ],
    });
    const tr = linha("ATL-142");
    expect(within(tr).getByRole("link", { name: "ATL-142" })).toBeInTheDocument();
    expect(within(tr).getByText("—")).toBeInTheDocument();
    expect(tr.textContent).not.toMatch(/NaN|null/);
    expect(within(tr).getByRole("img")).toHaveStyle({ width: "0%" });
  });
});
