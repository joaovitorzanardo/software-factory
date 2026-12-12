import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useNavigate, useParams } from "react-router";
import { AuthProvider } from "../../auth/AuthContext";
import { PIPELINE_EXAMPLES } from "../../components/pipelineExamples";
import { ExecutionsPage } from "./ExecutionsPage";
import type { ExecutionItem, ExecutionsResponse } from "./types";

const fetchMock = vi.fn();

function item(identifier: string, estado: "running" | "merged" | "waiting" | "failed" = "merged"): ExecutionItem {
  const base = PIPELINE_EXAMPLES[estado];
  return {
    ...base,
    identifier,
    title: `Title ${identifier}`,
    tokens: { total: 1000, cost_usd: 1.5 },
    updated_at: "2026-12-10T11:58:00Z",
    question: base.question ? { ...base.question, comment_id: "c1", answerable: true } : null,
  };
}

function corpo(extra: Partial<ExecutionsResponse> = {}): ExecutionsResponse {
  return {
    items: [item("PER-1"), item("PER-2")],
    total: 2,
    page: 1,
    page_size: 25,
    options: { types: ["Bug", "Feature"] },
    temporal_available: true,
    truncated: false,
    ...extra,
  };
}

function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), { status });
}

function Url() {
  return <output data-testid="url">{useLocation().search}</output>;
}

function Detalhe() {
  const state = useLocation().state as { focus?: string; from?: string } | null;
  return (
    <>
      <p>Detalhe {useParams().ref}</p>
      <output data-testid="nav-state">{JSON.stringify(state)}</output>
    </>
  );
}

function Voltar() {
  const navigate = useNavigate();
  return <button onClick={() => navigate(-1)}>Voltar histórico</button>;
}

function renderPage(path: string | string[] = "/executions") {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={typeof path === "string" ? [path] : path}>
        <Url />
        <Voltar />
        <Routes>
          <Route path="/executions" element={<ExecutionsPage />} />
          <Route path="/executions/:ref" element={<Detalhe />} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

const url = () => screen.getByTestId("url").textContent;
const chamadas = () => fetchMock.mock.calls.map(([path]) => String(path));
const params = (path: string) => new URLSearchParams(path.split("?")[1]);
const ultima = () => params(chamadas().at(-1)!);
const linhas = () => screen.queryAllByRole("button", { name: /^(Expand|Collapse) / });

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo())));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("ExecutionsPage", () => {
  it("chama a API com período 14d, page_size 25 e sort padrão", async () => {
    renderPage();
    await screen.findByText("PER-1");
    const [path] = chamadas();
    expect(path.startsWith("/api/executions?")).toBe(true);
    expect(Object.fromEntries(params(path))).toEqual({ period: "14d", page_size: "25" });
  });

  it("mostra o total no subtítulo e no painel", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ total: 42 }))));
    renderPage();
    expect(
      await screen.findByText("42 issues · every issue the factory picked up, through Planning, Implementation and Review."),
    ).toBeInTheDocument();
    expect(screen.getByText("42 issues")).toBeInTheDocument();
    expect(screen.getByText("All issues")).toBeInTheDocument();
  });

  it("filtro Status vai para a URL e para a API e zera a página", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ total: 60 }))));
    renderPage("/executions?page=2");
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("combobox", { name: /Status/ }));
    await userEvent.click(screen.getByRole("option", { name: "Failed" }));
    await waitFor(() => expect(ultima().get("state")).toBe("failed"));
    expect(ultima().has("page")).toBe(false);
    expect(url()).toContain("state=failed");
    expect(url()).not.toContain("page");
  });

  it("Type usa options.types", async () => {
    renderPage();
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    await waitFor(() => expect(ultima().get("type")).toBe("Bug"));
    expect(url()).toContain("type=Bug");
  });

  it("período Today vai para a URL", async () => {
    renderPage();
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("button", { name: "Today" }));
    expect(url()).toContain("period=today");
    await waitFor(() => expect(ultima().get("period")).toBe("today"));
  });

  it("ordenação alterna e vai para a URL", async () => {
    renderPage();
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("button", { name: "Updated first ↓" }));
    expect(url()).toContain("sort=cost");
    expect(await screen.findByRole("button", { name: "Highest cost first ↓" })).toBeInTheDocument();
    await waitFor(() => expect(ultima().get("sort")).toBe("cost"));
    await userEvent.click(screen.getByRole("button", { name: "Highest cost first ↓" }));
    expect(url()).not.toContain("sort");
    await waitFor(() => expect(ultima().has("sort")).toBe(false));
  });

  it("paginação", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ total: 42 }))));
    renderPage();
    expect(await screen.findByText("Showing 1–25 of 42 issues")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "2" }));
    expect(url()).toContain("page=2");
    await waitFor(() => expect(ultima().get("page")).toBe("2"));
  });

  it("página além do fim volta para a última", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ total: 42, items: [] }))));
    renderPage("/executions?page=9");
    await waitFor(() => expect(url()).toContain("page=2"));
    expect(screen.queryByText("No issues in this period")).toBeNull();
  });

  it("a correção da página substitui a entrada do histórico (Back não fica preso)", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ total: 42, items: [] }))));
    renderPage(["/executions", "/executions?page=9"]);
    await waitFor(() => expect(url()).toContain("page=2"));
    await userEvent.click(screen.getByRole("button", { name: "Voltar histórico" }));
    expect(url()).toBe("");
  });

  it("trocar o filtro fecha a linha aberta e não reabre ao voltar", async () => {
    renderPage();
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("button", { name: "Expand PER-1" }));
    expect(screen.getByRole("button", { name: "Collapse PER-1" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    await waitFor(() => expect(ultima().get("type")).toBe("Bug"));
    expect(await screen.findByRole("button", { name: "Expand PER-1" })).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByRole("button", { name: "Voltar histórico" }));
    await waitFor(() => expect(url()).toBe(""));
    expect(await screen.findByRole("button", { name: "Expand PER-1" })).toHaveAttribute("aria-expanded", "false");
  });

  it("lista vazia", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ total: 0, items: [] }))));
    renderPage();
    expect(await screen.findByText("No issues in this period")).toBeInTheDocument();
    expect(screen.getByText("Issues the factory picks up from Linear show up here.")).toBeInTheDocument();
  });

  it("mostra o carregamento enquanto a primeira carga não chega", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    renderPage();
    expect(screen.getByRole("status", { name: "Loading executions" })).toBeInTheDocument();
  });

  it("falha na primeira carga mostra Alert e Retry recarrega", async () => {
    fetchMock.mockImplementationOnce(() => Promise.resolve(json(500)));
    renderPage();
    expect(await screen.findByText("Couldn't load executions")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("PER-1")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load executions")).toBeNull();
  });

  it("filtro novo com falha não mostra as linhas do anterior", async () => {
    renderPage();
    await screen.findByText("PER-1");
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    expect(await screen.findByText("Couldn't load executions")).toBeInTheDocument();
    expect(screen.queryByText("PER-1")).toBeNull();
    expect(linhas()).toHaveLength(0);
    expect(screen.queryByText("Couldn't refresh executions")).toBeNull();
  });

  it("falha de polling mantém as linhas", async () => {
    vi.useFakeTimers();
    renderPage();
    await act(async () => {});
    expect(screen.getByText("PER-1")).toBeInTheDocument();
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300_000);
    });
    expect(screen.getByText("PER-1")).toBeInTheDocument();
    expect(screen.getByText("Couldn't refresh executions")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load executions")).toBeNull();
  });

  it("Temporal fora e truncated mostram Alert", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ temporal_available: false, truncated: true }))));
    renderPage();
    expect(await screen.findByText("Can't reach Temporal")).toBeInTheDocument();
    expect(screen.getByText("Live states are unavailable.")).toBeInTheDocument();
    expect(screen.getByText("Some runs aren't counted")).toBeInTheDocument();
    expect(screen.getByText("There are too many runs in this period. Choose a shorter one.")).toBeInTheDocument();
  });

  it("uma linha aberta por vez", async () => {
    renderPage();
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("button", { name: "Expand PER-1" }));
    await userEvent.click(screen.getByRole("button", { name: "Expand PER-2" }));
    expect(screen.getByRole("button", { name: "Collapse PER-2" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Expand PER-1" })).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByRole("button", { name: "Collapse PER-2" }));
    expect(screen.getByRole("button", { name: "Expand PER-2" })).toHaveAttribute("aria-expanded", "false");
  });

  it("Open execution navega para o detalhe", async () => {
    renderPage();
    await screen.findByText("PER-1");
    await userEvent.click(screen.getByRole("button", { name: "Expand PER-1" }));
    await userEvent.click(screen.getByRole("button", { name: /Open execution/ }));
    expect(await screen.findByText("Detalhe PER-1")).toBeInTheDocument();
  });

  it("Answer navega para o detalhe", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [item("PER-7", "waiting")], total: 1 }))));
    renderPage();
    await screen.findByText("PER-7");
    await userEvent.click(screen.getByRole("button", { name: "Expand PER-7" }));
    await userEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(await screen.findByText("Detalhe PER-7")).toBeInTheDocument();
  });

  it("Answer navega para o detalhe com foco", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [item("PER-7", "waiting")], total: 1 }))));
    renderPage();
    await screen.findByText("PER-7");
    await userEvent.click(screen.getByRole("button", { name: "Expand PER-7" }));
    await userEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(await screen.findByText("Detalhe PER-7")).toBeInTheDocument();
    const state = JSON.parse(screen.getByTestId("nav-state").textContent!);
    expect(state.focus).toBe("answer");
    expect(state.from).toMatch(/^\/executions/);
  });

  it("não mostra Illustrative data", async () => {
    renderPage();
    await screen.findByText("PER-1");
    expect(screen.queryByText(/Illustrative data/)).toBeNull();
  });

  it("polling usa 30 s com issue rodando e 5 min sem, sem busca extra após a primeira carga", async () => {
    vi.useFakeTimers();
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [item("PER-1", "running")], total: 1 }))));
    const { unmount } = renderPage();
    await act(async () => {});
    expect(chamadas()).toHaveLength(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(chamadas()).toHaveLength(2);
    unmount();

    fetchMock.mockClear();
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo())));
    renderPage();
    await act(async () => {});
    await act(async () => {});
    expect(chamadas()).toHaveLength(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(240_000);
    });
    expect(chamadas()).toHaveLength(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(chamadas()).toHaveLength(2);
  });

  it("linha que passa a rodar não gera busca extra e volta aos 30 s", async () => {
    vi.useFakeTimers();
    renderPage();
    await act(async () => {});
    expect(chamadas()).toHaveLength(1);
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [item("PER-1", "running")], total: 1 }))));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300_000);
    });
    expect(chamadas()).toHaveLength(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(chamadas()).toHaveLength(3);
  });
});
