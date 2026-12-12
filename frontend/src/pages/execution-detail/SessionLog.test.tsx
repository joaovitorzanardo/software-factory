import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { LOG_LINES_TESTS } from "./fixtures";
import { formatLogLine } from "./log";
import { SessionLog } from "./SessionLog";
import type { LogLine, LogPage } from "./types";
import { LOG_POLL_MS } from "./useSessionLog";

function resposta(corpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

function pagina(lines: LogLine[], next_cursor: number, done = false): LogPage {
  return { lines, next_cursor, done };
}

function linhas(prefixo: string, n: number, level = "INFO"): LogLine[] {
  return Array.from({ length: n }, (_, i) => ({ ts: "2026-12-12T10:00:00.000Z", level, text: `${prefixo}${i}` }));
}

// Responde na ordem dada; depois da última, repete uma página vazia que não termina.
function sequencia(respostas: Array<() => Response>) {
  let i = 0;
  return vi.fn(async (_url: string) => (i < respostas.length ? respostas[i++]!() : resposta(pagina([], 0))));
}

const urls = (fetchMock: ReturnType<typeof vi.fn>) => fetchMock.mock.calls.map((c) => String(c[0]));

async function montar(props: Partial<React.ComponentProps<typeof SessionLog>> = {}) {
  render(
    <AuthProvider>
      <ToastProvider>
        <SessionLog sessionKey="s-1" hasLog={true} durationS={30} {...props} />
      </ToastProvider>
    </AuthProvider>,
  );
  await act(async () => {});
}

async function avancar(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const linhasVisiveis = () => screen.getByRole("log").children.length;

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("SessionLog", () => {
  it("linhas chegam ao vivo e as abas contam", async () => {
    const fetchMock = sequencia([
      () => resposta(pagina(LOG_LINES_TESTS.slice(0, 6), 100)),
      () =>
        resposta(
          pagina(
            [LOG_LINES_TESTS[6]!, { ts: "2026-12-12T14:31:41.000Z", level: "ERROR", text: "checkout timed out" }],
            200,
          ),
        ),
    ]);
    vi.stubGlobal("fetch", fetchMock);
    await montar();
    expect(screen.getByRole("region", { name: "Logs" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All 6" })).toBeInTheDocument();
    await avancar(LOG_POLL_MS);
    expect(screen.getByRole("button", { name: "All 8" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Info 7" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Error 1" })).toHaveAttribute("data-alert");
    expect(linhasVisiveis()).toBe(8);
  });

  it("busca filtra a lista e não as contagens", async () => {
    vi.stubGlobal("fetch", sequencia([() => resposta(pagina(LOG_LINES_TESTS, 100))]));
    await montar();
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter logs" }), { target: { value: "refund" } });
    expect(linhasVisiveis()).toBe(1);
    expect(within(screen.getByRole("log")).getByText(/payments\/refund/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All 7" })).toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox", { name: "Filter logs" }), { target: { value: "nada disso" } });
    expect(screen.getByText("No lines match.")).toBeInTheDocument();
  });

  it("Pause congela e conta; Resume mostra tudo", async () => {
    vi.stubGlobal(
      "fetch",
      sequencia([() => resposta(pagina(LOG_LINES_TESTS, 100)), () => resposta(pagina(linhas("n", 14), 200))]),
    );
    await montar();
    fireEvent.click(screen.getByRole("button", { name: "❚❚ Pause" }));
    expect(screen.getByRole("checkbox", { name: "Auto-scroll" })).not.toBeChecked();
    await avancar(LOG_POLL_MS);
    expect(screen.getByText("Paused · 14 new lines")).toBeInTheDocument();
    expect(linhasVisiveis()).toBe(7);
    expect(screen.getByRole("button", { name: "All 7" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(linhasVisiveis()).toBe(21);
    expect(screen.getByRole("button", { name: "All 21" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Auto-scroll" })).toBeChecked();
    expect(screen.queryByText(/Paused/)).toBeNull();
  });

  it("done com pausa solta a pausa", async () => {
    vi.stubGlobal(
      "fetch",
      sequencia([() => resposta(pagina(LOG_LINES_TESTS, 100)), () => resposta(pagina(linhas("fim", 2), 200, true))]),
    );
    await montar();
    fireEvent.click(screen.getByRole("button", { name: "❚❚ Pause" }));
    await avancar(LOG_POLL_MS);
    expect(screen.queryByText(/Paused/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Auto-scroll" })).toBeNull();
    expect(linhasVisiveis()).toBe(9);
    expect(screen.getByText("fim0")).toBeInTheDocument();
    expect(screen.getByText("fim1")).toBeInTheDocument();
  });

  it("Copy copia o visível e mostra o toast", async () => {
    const writeText = vi.fn(async (_t: string) => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    vi.stubGlobal("fetch", sequencia([() => resposta(pagina(LOG_LINES_TESTS, 100))]));
    await montar();
    fireEvent.click(screen.getByRole("button", { name: "Info 7" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter logs" }), { target: { value: "payments" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    });
    expect(writeText).toHaveBeenCalledWith(
      [formatLogLine(LOG_LINES_TESTS[3]!), formatLogLine(LOG_LINES_TESTS[4]!)].join("\n"),
    );
    expect(screen.getByText("Copied 2 lines")).toBeInTheDocument();
  });

  it("falha ao copiar mostra o toast de erro", async () => {
    const writeText = vi.fn(async (_t: string) => {
      throw new Error("negado");
    });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    vi.stubGlobal("fetch", sequencia([() => resposta(pagina(LOG_LINES_TESTS.slice(0, 1), 100))]));
    await montar();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    });
    expect(screen.getByText("Couldn't copy")).toBeInTheDocument();
  });

  it("sem log mostra o aviso e não busca", async () => {
    const fetchMock = sequencia([]);
    vi.stubGlobal("fetch", fetchMock);
    await montar({ hasLog: false });
    expect(screen.getByText("No log recorded for this session.")).toBeInTheDocument();
    expect(urls(fetchMock).filter((u) => u.includes("/log"))).toHaveLength(0);
    expect(screen.queryByRole("link", { name: "Download ⤓" })).toBeNull();
    expect(screen.getByRole("button", { name: "Copy" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "❚❚ Pause" })).toBeNull();
  });

  it("log vazio", async () => {
    vi.stubGlobal("fetch", sequencia([() => resposta(pagina([], 0))]));
    await montar();
    expect(screen.getByText("No log lines yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download ⤓" })).toHaveAttribute("href", "/api/sessions/s-1/log/download");
    expect(screen.getByRole("button", { name: "Copy" })).toBeDisabled();
  });

  it("erro mostra Alert, mantém as linhas e Retry continua", async () => {
    const fetchMock = sequencia([
      () => resposta(pagina(LOG_LINES_TESTS, 120)),
      () => resposta({ detail: "falhou" }, 500),
      () => resposta(pagina(linhas("r", 1), 130)),
    ]);
    vi.stubGlobal("fetch", fetchMock);
    await montar();
    await avancar(LOG_POLL_MS);
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("Couldn't load the log");
    expect(alerta).toHaveTextContent("The factory API didn't respond.");
    expect(linhasVisiveis()).toBe(7);

    await act(async () => {
      fireEvent.click(within(alerta).getByRole("button", { name: "Retry" }));
    });
    expect(urls(fetchMock)[2]).toMatch(/\?cursor=120$/);
    expect(linhasVisiveis()).toBe(8);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("rolar para cima desmarca o Auto-scroll", async () => {
    vi.stubGlobal("fetch", sequencia([() => resposta(pagina(LOG_LINES_TESTS, 100))]));
    await montar();
    const log = screen.getByRole("log");
    Object.defineProperty(log, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(log, "clientHeight", { configurable: true, value: 540 });
    log.scrollTop = 100;
    fireEvent.scroll(log);
    expect(screen.getByRole("checkbox", { name: "Auto-scroll" })).not.toBeChecked();
  });

  it("poll sem linhas novas não rola de novo com o Auto-scroll ligado", async () => {
    vi.stubGlobal("fetch", sequencia([() => resposta(pagina(LOG_LINES_TESTS, 100))]));
    await montar();
    const log = screen.getByRole("log");
    // Conta as escritas em scrollTop: o efeito do Auto-scroll só deve rolar quando a lista muda.
    let escritas = 0;
    let topo = 0;
    Object.defineProperty(log, "scrollTop", {
      configurable: true,
      get: () => topo,
      set: (v: number) => {
        escritas += 1;
        topo = v;
      },
    });
    expect(screen.getByRole("checkbox", { name: "Auto-scroll" })).toBeChecked();
    await avancar(LOG_POLL_MS);
    await avancar(LOG_POLL_MS);
    expect(escritas).toBe(0);
  });
});
