import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { AuthProvider } from "../../auth/AuthContext";
import { AuthNotice } from "../../auth/AuthNotice";
import { issuesFixture, usageFixture } from "./fixtures";
import type { UsageIssuesResponse, UsageResponse } from "./types";
import { UsagePage } from "./UsagePage";
import { USAGE_POLL_MS } from "./useUsageData";

const fetchMock = vi.fn();

function resposta(corpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

const VAZIO: UsageResponse = { ...usageFixture, by_kind: [], by_project: [], token_mix: [], summary: null, notes: { by_kind: null, token_mix: null } };
const ISSUES_VAZIO: UsageIssuesResponse = { ...issuesFixture, total: 0, items: [], median_usd: null };

// Responde por caminho; `usage` e `issues` podem ser trocados por teste.
function rotear(usage: UsageResponse = usageFixture, issues: UsageIssuesResponse = issuesFixture) {
  fetchMock.mockImplementation(async (url: string) => resposta(url.startsWith("/api/usage/issues") ? issues : usage));
}

function Url() {
  return <span data-testid="url">{useLocation().search}</span>;
}

function montar(path = "/usage") {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <AuthNotice />
        <UsagePage />
        <Url />
      </MemoryRouter>
    </AuthProvider>,
  );
}

const urlAtual = () => screen.getByTestId("url").textContent;
const usageUrls = () => fetchMock.mock.calls.map((c) => c[0] as string).filter((u) => u.startsWith("/api/usage?"));

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("UsagePage", () => {
  it("renders the screen", async () => {
    rotear();
    montar();
    expect(await screen.findByRole("heading", { level: 1, name: "Usage" })).toBeInTheDocument();
    expect(
      screen.getByText("Where the factory’s estimated cost goes: by project, pipeline stage and session. Tests are not counted."),
    ).toBeInTheDocument();
    for (const rotulo of ["Est. cost", "Cost per merged issue", "Median cost per issue", "Claude window"]) {
      expect(await screen.findByText(rotulo)).toBeInTheDocument();
    }
    for (const nome of ["Cost by project and stage", "Where in the pipeline", "Token mix by stage", "Issues by cost"]) {
      expect(screen.getByRole("region", { name: nome })).toBeInTheDocument();
    }
    expect(screen.getByText(usageFixture.summary!)).toBeInTheDocument();
    expect(
      screen.getByText(
        "cost is the estimate at API prices recorded per session; with a Claude subscription it is not the amount billed. Outlier = more than 2× the median issue. run_tests is not counted.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Illustrative data/)).not.toBeInTheDocument();
  });

  it("no generated text when null", async () => {
    rotear({ ...usageFixture, summary: null, notes: { by_kind: null, token_mix: null } });
    montar();
    await screen.findByRole("region", { name: "Issues by cost" });
    expect(screen.queryByText(usageFixture.summary!)).not.toBeInTheDocument();
    expect(screen.queryByText(usageFixture.notes.by_kind!)).not.toBeInTheDocument();
    expect(screen.queryByText(usageFixture.notes.token_mix!)).not.toBeInTheDocument();
  });

  it("loading", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    montar();
    expect(screen.getByRole("status")).toHaveTextContent("Loading usage…");
    expect(screen.getByRole("combobox", { name: /Project/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Today" })).toBeInTheDocument();
  });

  it("filters live in the URL", async () => {
    rotear();
    montar();
    const user = userEvent.setup();
    await screen.findByRole("region", { name: "Issues by cost" });
    await user.click(screen.getByRole("combobox", { name: /Project/ }));
    await user.click(screen.getByRole("option", { name: "Atlas" }));
    expect(urlAtual()).toBe("?project=p-atlas");
    expect(usageUrls().at(-1)).toContain("project=p-atlas");
    await user.click(screen.getByRole("combobox", { name: /Epic/ }));
    expect(screen.getByRole("option", { name: "PER-11 · Criar GUI" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Today" }));
    expect(urlAtual()).toContain("period=today");
    expect(usageUrls().at(-1)).toContain("period=today");
  });

  it("options survive a filter change", async () => {
    rotear();
    montar();
    const user = userEvent.setup();
    await screen.findByRole("region", { name: "Issues by cost" });
    fetchMock.mockImplementation(() => new Promise(() => {}));
    await user.click(screen.getByRole("combobox", { name: /Project/ }));
    await user.click(screen.getByRole("option", { name: "Atlas" }));
    expect(screen.getByRole("status")).toHaveTextContent("Loading usage…");
    const caixa = screen.getByRole("combobox", { name: /Project/ });
    expect(caixa).toHaveTextContent("Atlas");
    expect(caixa).not.toHaveTextContent("p-atlas");
  });

  it("click on a project", async () => {
    rotear();
    montar();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Filter by Atlas" }));
    expect(urlAtual()).toBe("?project=p-atlas");
  });

  it("empty period", async () => {
    rotear(VAZIO, ISSUES_VAZIO);
    montar();
    expect(await screen.findByText("No sessions in this period")).toBeInTheDocument();
    expect(screen.getByText("Costs show up here once the factory runs a session.")).toBeInTheDocument();
    expect(screen.getByText("Est. cost")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Cost by project and stage" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Issues by cost" })).not.toBeInTheDocument();
  });

  it("no match", async () => {
    rotear(VAZIO, ISSUES_VAZIO);
    montar("/usage?project=p1&type=Bug&period=today");
    const user = userEvent.setup();
    expect(await screen.findByText("No sessions match these filters")).toBeInTheDocument();
    expect(screen.getByText("Try other filters or a longer period.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(urlAtual()).toBe("?period=today");
  });

  it("error on first load", async () => {
    fetchMock.mockImplementation(async () => resposta({}, 500));
    montar();
    const user = userEvent.setup();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("Couldn't load usage data.");
    rotear();
    await user.click(within(alerta).getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("region", { name: "Issues by cost" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("error while polling", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    rotear();
    montar();
    expect(await screen.findByRole("region", { name: "Issues by cost" })).toBeInTheDocument();
    fetchMock.mockImplementation(async () => resposta({}, 500));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(USAGE_POLL_MS + 100);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load usage data.");
    expect(screen.getByRole("region", { name: "Issues by cost" })).toBeInTheDocument();
  });

  it("401 without data shows only the sign-in notice", async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (url === "/api/session") return new Response(null, { status: 204 });
      return resposta({}, 401);
    });
    montar();
    const user = userEvent.setup();
    expect(await screen.findByText("Sign in to the factory")).toBeInTheDocument();
    expect(screen.queryByText("Loading usage…")).not.toBeInTheDocument();
    expect(screen.queryByText("Couldn't load usage data.")).not.toBeInTheDocument();
    // Depois de entrar de novo, a carga recomeça e o aviso de carregamento volta.
    fetchMock.mockImplementation(async (url: string) => {
      if (url === "/api/session") return new Response(null, { status: 204 });
      return new Promise<Response>(() => {});
    });
    await user.type(screen.getByLabelText("FACTORY_API_TOKEN"), "segredo");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByText("Loading usage…")).toBeInTheDocument();
    expect(screen.queryByText("Sign in to the factory")).not.toBeInTheDocument();
  });
});
