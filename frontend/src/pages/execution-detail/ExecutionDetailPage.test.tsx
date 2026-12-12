import { act, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { ExecutionDetailPage } from "./ExecutionDetailPage";
import { DETAIL, LOG_LINES_TESTS, SESSION_AI, SESSION_TESTS } from "./fixtures";
import type { ExecutionDetailResponse, LogPage, SessionDetail } from "./types";
import { LIVE_POLL_MS } from "./useExecutionDetail";
import { LOG_POLL_MS } from "./useSessionLog";

const fetchMock = vi.fn();
const resposta = (status: number, corpo?: unknown) =>
  new Response(corpo === undefined ? null : JSON.stringify(corpo), { status });

const KEY_ANALYZE = "s-impl-3a";
const KEY_CODEX = "s-impl-2";

let detalhe: (ref: string) => Response | Promise<Response>;
let sessao: (key: string) => Response | Promise<Response>;
let envio: (path: string, init: RequestInit) => Response | Promise<Response>;
let logDe: (key: string, cursor: number) => Response | Promise<Response>;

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
      <ToastProvider>
        <MemoryRouter initialEntries={[entrada]}>
          <Navegar />
          <Routes>
            <Route path="/executions/:ref" element={<><ExecutionDetailPage /><Sonda /></>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </AuthProvider>,
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  detalhe = () => resposta(200, DETAIL);
  sessao = (key) =>
    resposta(200, key === "s-impl-3c" ? SESSION_TESTS : ({ ...SESSION_AI, key } satisfies SessionDetail));
  envio = () => resposta(200, { status: "posted", comment_id: "x", sha: "x" });
  logDe = () => resposta(200, { lines: [], next_cursor: 0, done: true } satisfies LogPage);
  fetchMock.mockImplementation((path: string, init?: RequestInit) => {
    if (path.includes("/log?")) {
      const [base, query] = path.split("?");
      const key = decodeURIComponent(base!.split("/")[3]!);
      return Promise.resolve(logDe(key, Number(new URLSearchParams(query).get("cursor"))));
    }
    if (init?.method === "POST") return Promise.resolve(envio(path, init));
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

  describe("log da sessão", () => {
    const pagina = (lines: LogPage["lines"], next_cursor: number, done: boolean) =>
      resposta(200, { lines, next_cursor, done } satisfies LogPage);
    const chamadasLog = () => fetchMock.mock.calls.map((c) => String(c[0])).filter((u) => u.includes("/log?"));

    it("mostra o log da sessão selecionada", async () => {
      logDe = () => pagina(LOG_LINES_TESTS, 100, false);
      montar();
      expect(await screen.findByText("Running test_command from .factory.toml: npm test")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "❚❚ Pause" })).toBeInTheDocument();
      expect(chamadasLog()[0]).toBe("/api/sessions/s-impl-3c/log?cursor=0");
    });

    it("ao terminar, some o Pause e a lista continua", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const extra = { ts: "2026-12-12T14:31:40.000Z", level: "INFO", text: "Tests passed" };
      logDe = (_key, cursor) =>
        cursor === 0 ? pagina(LOG_LINES_TESTS, 100, false) : pagina([extra], 120, true);
      montar();
      await screen.findByText("Running test_command from .factory.toml: npm test");
      expect(screen.getByRole("button", { name: "❚❚ Pause" })).toBeInTheDocument();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(LOG_POLL_MS);
      });
      expect(await screen.findByText("Tests passed")).toBeInTheDocument();
      expect(screen.getByRole("log").children).toHaveLength(8);
      expect(screen.queryByRole("button", { name: "❚❚ Pause" })).toBeNull();
    });

    it("trocar de sessão troca o log", async () => {
      logDe = (key) =>
        key === KEY_ANALYZE
          ? pagina([{ ts: "2026-12-12T14:20:00.000Z", level: "INFO", text: "analisando a falha" }], 10, true)
          : pagina(LOG_LINES_TESTS, 100, false);
      montar();
      await screen.findByText("Running test_command from .factory.toml: npm test");
      await userEvent.click(screen.getByRole("button", { name: /analyze_failure/ }));
      expect(await screen.findByText("analisando a falha")).toBeInTheDocument();
      expect(chamadasLog().at(-1)).toBe(`/api/sessions/${KEY_ANALYZE}/log?cursor=0`);
      expect(screen.queryByText("Running test_command from .factory.toml: npm test")).toBeNull();
      expect(screen.getByRole("log").children).toHaveLength(1);
    });

    it("sessão sem log", async () => {
      const semLog: ExecutionDetailResponse = structuredClone(DETAIL);
      const no = semLog.runs.flatMap((r) => r.attempts.flatMap((a) => a.sessions)).find((x) => x.key === "s-impl-3c")!;
      no.has_log = false;
      detalhe = () => resposta(200, semLog);
      montar();
      expect(await screen.findByText("No log recorded for this session.")).toBeInTheDocument();
      expect(chamadasLog()).toHaveLength(0);
    });
  });

  describe("ações", () => {
    const pergunta = (over: Partial<NonNullable<ExecutionDetailResponse["header"]["question"]>> = {}) => ({
      text: "Which timeout?", reason: null, reason_text: null, created_at: "2026-11-26T14:30:00Z", expires_at: null,
      expires_soon: false, comment_id: "c1", merge_approval: false, files: [], sha: null, sha_short: null, answerable: true,
      ...over,
    });
    const waiting = (q = pergunta()): ExecutionDetailResponse => ({
      ...DETAIL,
      header: { ...DETAIL.header, state: "waiting", question: q },
    });
    const posts = () => fetchMock.mock.calls.filter((c) => (c[1] as RequestInit | undefined)?.method === "POST");
    const bloco = () => screen.queryByRole("region", { name: "Answer" });

    it("Answer posta a resposta e esconde o bloco", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      detalhe = () => resposta(200, waiting());
      montar();
      const campo = await screen.findByRole("textbox", { name: "Answer" });
      await user.type(campo, "30s");
      await user.click(within(bloco()!).getByRole("button", { name: "Answer" }));
      expect(await screen.findByText("Answer posted")).toBeInTheDocument();
      expect(posts()).toHaveLength(1);
      expect(posts()[0]![0]).toBe("/api/executions/COM-89/answer");
      expect(JSON.parse((posts()[0]![1] as RequestInit).body as string)).toEqual({ text: "30s" });
      expect(bloco()).toBeNull();
      // o próximo poll ainda traz a pergunta c1 (webhook não chegou): o bloco não volta
      await act(async () => {
        await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
      });
      expect(bloco()).toBeNull();
      expect(screen.queryByRole("button", { name: "Answer" })).toBeNull();
    });

    it("clique duplo no Answer envia uma vez só", async () => {
      let solta!: () => void;
      envio = () => new Promise((r) => (solta = () => r(resposta(200, { status: "posted", comment_id: "x" }))));
      detalhe = () => resposta(200, waiting());
      montar();
      await userEvent.type(await screen.findByRole("textbox", { name: "Answer" }), "ok");
      const botao = within(bloco()!).getByRole("button", { name: "Answer" });
      await userEvent.dblClick(botao);
      expect(posts()).toHaveLength(1);
      await act(async () => solta());
    });

    it("poll durante o envio não apaga o texto", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      envio = () => resposta(502, { detail: "x" });
      detalhe = () => resposta(200, waiting());
      montar();
      const campo = await screen.findByRole("textbox", { name: "Answer" });
      await user.type(campo, "30s");
      await act(async () => {
        await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
      });
      expect(screen.getByRole("textbox", { name: "Answer" })).toHaveValue("30s");
    });

    it("erro na resposta mostra Retry e mantém o texto", async () => {
      envio = () => resposta(502, { detail: "x" });
      detalhe = () => resposta(200, waiting());
      montar();
      await userEvent.type(await screen.findByRole("textbox", { name: "Answer" }), "30s");
      await userEvent.click(within(bloco()!).getByRole("button", { name: "Answer" }));
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent("Couldn't post the answer");
      expect(screen.getByRole("textbox", { name: "Answer" })).toHaveValue("30s");
      envio = () => resposta(200, { status: "posted", comment_id: "x" });
      await userEvent.click(within(alerta).getByRole("button", { name: "Retry" }));
      expect(await screen.findByText("Answer posted")).toBeInTheDocument();
      expect(posts()).toHaveLength(2);
    });

    it("Answer da barra foca o campo", async () => {
      detalhe = () => resposta(200, waiting());
      montar();
      await screen.findByRole("textbox", { name: "Answer" });
      const barra = screen.getAllByRole("button", { name: "Answer" }).find((b) => !bloco()!.contains(b))!;
      await userEvent.click(barra);
      expect(screen.getByRole("textbox", { name: "Answer" })).toHaveFocus();
    });

    it("chegar com state focus answer foca o campo", async () => {
      detalhe = () => resposta(200, waiting());
      montar({ pathname: "/executions/COM-89", state: { focus: "answer" } });
      expect(await screen.findByRole("textbox", { name: "Answer" })).toHaveFocus();
    });

    it("Stop confirma e pausa", async () => {
      detalhe = () => resposta(200, DETAIL);
      envio = () => resposta(200, { status: "paused" });
      montar();
      await screen.findByText("Fix checkout timeout");
      await userEvent.click(screen.getByRole("button", { name: "Stop" }));
      let dialogo = screen.getByRole("dialog");
      expect(dialogo).toHaveTextContent("Stop COM-89?");
      await userEvent.click(within(dialogo).getByRole("button", { name: "Cancel" }));
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(posts()).toHaveLength(0);
      await userEvent.click(screen.getByRole("button", { name: "Stop" }));
      dialogo = screen.getByRole("dialog");
      await userEvent.click(within(dialogo).getByRole("button", { name: "Stop" }));
      expect(await screen.findByText("Stopped · resumes from To Do")).toBeInTheDocument();
      expect(posts()[0]![0]).toBe("/api/executions/COM-89/stop");
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    });

    it("Esc e Cancel durante o envio não fecham o diálogo", async () => {
      let solta!: () => void;
      envio = () => new Promise((r) => (solta = () => r(resposta(200, { status: "paused" }))));
      montar();
      await screen.findByText("Fix checkout timeout");
      await userEvent.click(screen.getByRole("button", { name: "Stop" }));
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Stop" }));
      await userEvent.keyboard("{Escape}");
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      expect(posts()).toHaveLength(1);
      await act(async () => solta());
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    });

    it("Approve merge envia o sha completo", async () => {
      const sha = "a".repeat(40);
      detalhe = () => resposta(200, waiting(pergunta({ merge_approval: true, files: ["infra/prod.tf", ".github/workflows/ci.yml"], sha, sha_short: "aaaaaaa" })));
      montar();
      expect(await screen.findByRole("button", { name: "Approve merge" })).toBeInTheDocument();
      expect(bloco()).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "Approve merge" }));
      const dialogo = screen.getByRole("dialog");
      expect(dialogo).toHaveTextContent("infra/prod.tf");
      expect(dialogo).toHaveTextContent("aaaaaaa");
      await userEvent.click(within(dialogo).getByRole("button", { name: "Approve merge" }));
      expect(await screen.findByText("Merge approved")).toBeInTheDocument();
      expect(posts()[0]![0]).toBe("/api/executions/COM-89/approve-merge");
      expect(JSON.parse((posts()[0]![1] as RequestInit).body as string)).toEqual({ sha });
      expect(screen.queryByRole("button", { name: "Approve merge" })).toBeNull();
    });

    it("409 no Approve merge fecha o diálogo e recarrega", async () => {
      envio = () => resposta(409, { detail: "x" });
      detalhe = () => resposta(200, waiting(pergunta({ merge_approval: true, files: ["infra/prod.tf"], sha: "a".repeat(40), sha_short: "aaaaaaa" })));
      montar();
      await userEvent.click(await screen.findByRole("button", { name: "Approve merge" }));
      const gets = () => fetchMock.mock.calls.filter((c) => c[0] === "/api/executions/COM-89").length;
      const antes = gets();
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve merge" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      await waitFor(() => expect(gets()).toBe(antes + 1));
    });

    it("409 recarrega o detalhe", async () => {
      envio = () => resposta(409, { detail: "x" });
      detalhe = () => resposta(200, waiting());
      montar();
      await userEvent.type(await screen.findByRole("textbox", { name: "Answer" }), "x");
      const gets = () => fetchMock.mock.calls.filter((c) => c[0] === "/api/executions/COM-89").length;
      const antes = gets();
      await userEvent.click(within(bloco()!).getByRole("button", { name: "Answer" }));
      await screen.findByRole("alert");
      await waitFor(() => expect(gets()).toBe(antes + 1));
    });

    it("Temporal fora desabilita Stop", async () => {
      detalhe = () => resposta(200, { ...DETAIL, temporal_available: false });
      montar();
      expect(await screen.findByRole("button", { name: "Stop" })).toBeDisabled();
    });

    it("trocar de issue não leva o texto digitado", async () => {
      detalhe = (ref) => resposta(200, ref === "COM-90"
        ? { ...waiting(pergunta({ comment_id: "c2" })), header: { ...waiting(pergunta({ comment_id: "c2" })).header, identifier: "COM-90" } }
        : waiting());
      montar();
      await userEvent.type(await screen.findByRole("textbox", { name: "Answer" }), "texto da 89");
      await userEvent.click(screen.getByRole("button", { name: "ir" }));
      await waitFor(() => expect(screen.getByTestId("sonda")).toHaveTextContent("COM-90"));
      await waitFor(() => expect(chamadas("/api/executions/COM-90")).toBeGreaterThan(0));
      expect(await screen.findByRole("textbox", { name: "Answer" })).toHaveValue("");
    });

    it("trocar de issue fecha o diálogo aberto", async () => {
      montar();
      await screen.findByText("Fix checkout timeout");
      await userEvent.click(screen.getByRole("button", { name: "Stop" }));
      expect(screen.getByRole("dialog")).toHaveTextContent("Stop COM-89?");
      await userEvent.click(screen.getByRole("button", { name: "ir" }));
      await waitFor(() => expect(screen.getByTestId("sonda")).toHaveTextContent("COM-90"));
      await screen.findByText("Fix checkout timeout");
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("o foco inicial não volta com uma pergunta nova", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      detalhe = () => resposta(200, waiting());
      montar({ pathname: "/executions/COM-89", state: { focus: "answer" } });
      expect(await screen.findByRole("textbox", { name: "Answer" })).toHaveFocus();
      detalhe = () => resposta(200, waiting(pergunta({ comment_id: "c9" })));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
      });
      expect(await screen.findByRole("textbox", { name: "Answer" })).not.toHaveFocus();
    });
  });
});
