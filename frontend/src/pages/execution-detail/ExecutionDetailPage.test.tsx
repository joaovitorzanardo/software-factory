import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { AuthProvider } from "../../auth/AuthContext";
import { ExecutionDetailPage } from "./ExecutionDetailPage";
import { DETAIL, SESSION_AI, SESSION_TESTS } from "./fixtures";
import type { ExecutionDetailResponse, SessionDetail } from "./types";
import { LIVE_POLL_MS } from "./useExecutionDetail";

const fetchMock = vi.fn();
const resposta = (status: number, corpo?: unknown) =>
  new Response(corpo === undefined ? null : JSON.stringify(corpo), { status });

const KEY_ANALYZE = "s-impl-3a";
const KEY_CODEX = "s-impl-2";

let detalhe: (ref: string) => Response | Promise<Response>;
let sessao: (key: string) => Response | Promise<Response>;

function Sonda() {
  const l = useLocation();
  return <div data-testid="sonda">{l.pathname + l.search}</div>;
}
function Navegar() {
  const nav = useNavigate();
  return <button onClick={() => nav("/executions/COM-90")}>ir</button>;
}
function montar(entrada: string | { pathname: string; state?: unknown } = "/executions/COM-89") {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[entrada]}>
        <Navegar />
        <Routes>
          <Route path="/executions/:ref" element={<><ExecutionDetailPage /><Sonda /></>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  detalhe = () => resposta(200, DETAIL);
  sessao = (key) =>
    resposta(200, key === "s-impl-3c" ? SESSION_TESTS : ({ ...SESSION_AI, key } satisfies SessionDetail));
  fetchMock.mockImplementation((path: string) => {
    if (path.startsWith("/api/executions/")) return Promise.resolve(detalhe(decodeURIComponent(path.split("/").pop()!)));
    if (path.startsWith("/api/sessions/")) return Promise.resolve(sessao(decodeURIComponent(path.split("/").pop()!)));
    return Promise.resolve(resposta(404));
  });
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const chamadas = (prefixo: string) => fetchMock.mock.calls.filter((c) => String(c[0]).startsWith(prefixo)).length;

describe("ExecutionDetailPage", () => {
  it("renders header, cards, stepper, tree and the running session by default", async () => {
    montar();
    expect(await screen.findByText("Fix checkout timeout")).toBeInTheDocument();
    expect(screen.getByText("$0.84")).toBeInTheDocument();
    expect(screen.getByText("Runs & sessions")).toBeInTheDocument();
    expect(screen.getAllByText("Planning").length).toBeGreaterThanOrEqual(2); // stepper e árvore
    expect(await screen.findByText(/None · test command/)).toBeInTheDocument();
  });

  it("selecting a session updates the URL and the session header", async () => {
    montar();
    await screen.findByText(/None · test command/);
    await userEvent.click(screen.getByRole("button", { name: /analyze_failure/ }));
    expect(screen.getByTestId("sonda")).toHaveTextContent(`/executions/COM-89?session=${KEY_ANALYZE}`);
    expect(await screen.findByText("Completed")).toBeInTheDocument();
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[0] === `/api/sessions/${KEY_ANALYZE}`)).toBe(true));
    expect(screen.getByText("1%")).toBeInTheDocument();
  });

  it("opens the session from the URL", async () => {
    montar(`/executions/COM-89?session=${KEY_CODEX}`);
    expect(await screen.findByText(/failover from Claude/)).toBeInTheDocument();
    expect(screen.getAllByText("Attempt 2").length).toBeGreaterThan(0);
  });

  it("unknown session in the URL falls back to the default", async () => {
    montar("/executions/COM-89?session=velha");
    expect(await screen.findByText(/None · test command/)).toBeInTheDocument();
  });

  it("session header follows the tree node while the detail loads", async () => {
    sessao = () => new Promise(() => {});
    montar(`/executions/COM-89?session=${KEY_CODEX}`);
    expect(await screen.findByText(/failover from Claude/)).toBeInTheDocument();
    expect(screen.getAllByText("implement_fix").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Codex").length).toBeGreaterThan(0);
  });

  it("refreshes while running", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    montar();
    await screen.findByText("Fix checkout timeout");
    expect(screen.queryByText("nova_sessao")).toBeNull();
    const nova: ExecutionDetailResponse = structuredClone(DETAIL);
    const sessoes = nova.runs[1]!.attempts[3]!.sessions;
    sessoes.push({ ...sessoes[1]!, key: "s-nova", activity: "nova_sessao", status: "completed" });
    nova.header.running_for_s = 300;
    detalhe = () => resposta(200, nova);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(await screen.findByText("nova_sessao")).toBeInTheDocument();
  });

  it("404 shows Issue not found with a link to Executions", async () => {
    detalhe = () => resposta(404);
    montar();
    expect(await screen.findByText("Issue not found")).toBeInTheDocument();
    expect(screen.getByText("No issue matches COM-89.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View all executions" })).toHaveAttribute("href", "/executions");
  });

  it("back link keeps the Executions filters", async () => {
    const { unmount } = montar({ pathname: "/executions/COM-89", state: { from: "/executions?state=running" } });
    expect(await screen.findByRole("link", { name: /All issues/ })).toHaveAttribute("href", "/executions?state=running");
    unmount();
    montar({ pathname: "/executions/COM-89", state: { from: "https://x" } });
    expect(await screen.findByRole("link", { name: /All issues/ })).toHaveAttribute("href", "/executions");
  });

  it("selecionar uma sessão preserva o state.from do link de volta", async () => {
    montar({ pathname: "/executions/COM-89", state: { from: "/executions?state=running" } });
    await screen.findByText(/None · test command/);
    await userEvent.click(screen.getByRole("button", { name: /analyze_failure/ }));
    expect(screen.getByTestId("sonda")).toHaveTextContent(`session=${KEY_ANALYZE}`);
    expect(screen.getByRole("link", { name: /All issues/ })).toHaveAttribute("href", "/executions?state=running");
  });

  it("keeps data and shows Retry when polling fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    montar();
    await screen.findByText("Fix checkout timeout");
    detalhe = () => resposta(500);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(await screen.findByText("Couldn't load this execution")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByText("$0.84")).toBeInTheDocument();
  });

  it("shows Retry when the first load fails", async () => {
    detalhe = () => resposta(500);
    montar();
    expect(await screen.findByText("Couldn't load this execution")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading execution" })).toBeNull();
    detalhe = () => resposta(200, DETAIL);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("$0.84")).toBeInTheDocument();
  });

  it("401 does not show the Alert", async () => {
    detalhe = () => resposta(401);
    montar();
    await waitFor(() => expect(chamadas("/api/executions/")).toBeGreaterThan(0));
    await act(async () => {});
    expect(screen.queryByText("Couldn't load this execution")).toBeNull();
  });

  it("Temporal down", async () => {
    const down: ExecutionDetailResponse = {
      ...DETAIL,
      header: { ...DETAIL.header, state: null, steps: [] },
      runs: [],
      temporal_available: false,
    };
    detalhe = () => resposta(200, down);
    montar();
    expect(await screen.findByText("Temporal is unreachable")).toBeInTheDocument();
    expect(screen.getByText("State and stages may be out of date.")).toBeInTheDocument();
    expect(screen.getByText("No sessions yet")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Session" })).toBeNull();
    expect(chamadas("/api/sessions/")).toBe(0);
  });

  it("does not show the previous ref's data", async () => {
    montar();
    await screen.findByText("Fix checkout timeout");
    detalhe = (ref) => (ref === "COM-90" ? new Promise(() => {}) : resposta(200, DETAIL));
    await userEvent.click(screen.getByRole("button", { name: "ir" }));
    expect(await screen.findByRole("status", { name: "Loading execution" })).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("Fix checkout timeout")).toBeNull();
  });
});
