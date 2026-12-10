import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, MemoryRouter, RouterProvider, useLocation } from "react-router";
import { useFilterParams, type PresetPeriod } from "./useFilterParams";

const PRESETS: PresetPeriod[] = ["today", "week", "14d"];
const STATES = ["running", "failed"];

function Tela() {
  const { filters, setFilter, setPeriod, setPage, query } = useFilterParams({
    defaultPeriod: "14d",
    presets: PRESETS,
    states: STATES,
  });
  const range = { period: "range", from: "2026-12-01", to: "2026-12-07" } as const;
  return (
    <div>
      <output data-testid="url">{useLocation().search}</output>
      <output data-testid="filters">{JSON.stringify(filters)}</output>
      <output data-testid="query">{query.toString()}</output>
      <button onClick={() => setFilter("state", "running")}>running</button>
      <button onClick={() => setFilter("state", "failed")}>failed</button>
      <button onClick={() => setFilter("state", null)}>sem state</button>
      <button onClick={() => setFilter("type", "Bug")}>bug</button>
      <button onClick={() => setPeriod({ period: "today" })}>today</button>
      <button onClick={() => setPeriod(range)}>range</button>
      <button onClick={() => setPage(2)}>pagina 2</button>
      <button onClick={() => setPage(1)}>pagina 1</button>
    </div>
  );
}

function abrir(search: string) {
  return render(
    <MemoryRouter initialEntries={[`/${search}`]}>
      <Tela />
    </MemoryRouter>,
  );
}

const url = () => screen.getByTestId("url").textContent;
const query = () => screen.getByTestId("query").textContent;
const filtros = () => JSON.parse(screen.getByTestId("filters").textContent!);
const clicar = (nome: string) => userEvent.click(screen.getByRole("button", { name: nome }));

describe("useFilterParams", () => {
  it("reads url", () => {
    abrir("?state=failed&type=Bug&project=p1&epic=PER-1&period=range&from=2026-12-01&to=2026-12-07&page=2");
    expect(filtros()).toEqual({
      state: "failed",
      type: "Bug",
      project: "p1",
      epic: "PER-1",
      period: { period: "range", from: "2026-12-01", to: "2026-12-07" },
      page: 2,
    });
    expect(query()).toBe(
      "state=failed&type=Bug&project=p1&epic=PER-1&period=range&from=2026-12-01&to=2026-12-07&page=2",
    );
  });

  it("accepts a single day range", () => {
    abrir("?period=range&from=2026-12-07&to=2026-12-07");
    expect(filtros().period).toEqual({ period: "range", from: "2026-12-07", to: "2026-12-07" });
  });

  it("defaults", () => {
    abrir("");
    expect(filtros()).toEqual({
      state: null,
      type: null,
      project: null,
      epic: null,
      period: { period: "14d" },
      page: 1,
    });
    expect(query()).toBe("period=14d");
    expect(url()).toBe("");
  });

  it.each([
    "?period=yesterday",
    "?period=range&from=2026-13-01&to=2026-12-07",
    "?period=range&from=2026-02-30&to=2026-12-07",
    "?period=range&from=2026-12-01&to=2026-02-30",
    "?period=range&from=2026-12-07&to=2026-12-01",
    "?period=range&from=2026-12-01",
    "?period=range",
    "?period=30d",
    "?period=14d&from=2026-12-01&to=2026-12-07",
    "?from=2026-12-01&to=2026-12-07",
    "?state=bogus",
    "?type=",
    "?page=0",
    "?page=abc",
    "?page=-1",
    "?page=1.5",
    "?page=2abc",
    "?page=1234567890123456789012",
  ])("ignores invalid values: %s", (search) => {
    abrir(search);
    expect(filtros()).toEqual({
      state: null,
      type: null,
      project: null,
      epic: null,
      period: { period: "14d" },
      page: 1,
    });
    expect(query()).toBe("period=14d");
  });

  it("writes url", async () => {
    abrir("");
    await clicar("running");
    expect(url()).toBe("?state=running");
    await clicar("range");
    expect(url()).toBe("?state=running&period=range&from=2026-12-01&to=2026-12-07");
    await clicar("sem state");
    expect(url()).toBe("?period=range&from=2026-12-01&to=2026-12-07");
    await clicar("today");
    expect(url()).toBe("?period=today");
  });

  it.each([
    ["bug", "?type=Bug"],
    ["today", "?period=today"],
  ])("changing a filter resets page: %s", async (botao, esperado) => {
    abrir("?page=3");
    await clicar(botao);
    expect(url()).toBe(esperado);
  });

  it("sets and clears page", async () => {
    abrir("?state=failed");
    await clicar("pagina 2");
    expect(url()).toBe("?state=failed&page=2");
    await clicar("pagina 1");
    expect(url()).toBe("?state=failed");
  });

  it("back restores previous filters", async () => {
    const router = createMemoryRouter([{ path: "/", element: <Tela /> }]);
    render(<RouterProvider router={router} />);
    await clicar("failed");
    expect(filtros().state).toBe("failed");
    await act(() => router.navigate(-1));
    expect(filtros().state).toBeNull();
  });
});
