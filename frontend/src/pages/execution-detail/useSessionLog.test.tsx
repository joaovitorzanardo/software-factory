import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import type { LogLine, LogPage } from "./types";
import { LOG_PAGE_LINES, LOG_POLL_MS, useSessionLog } from "./useSessionLog";

const wrapper = ({ children }: { children: ReactNode }) => <AuthProvider>{children}</AuthProvider>;

function resposta(corpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

function linhas(prefixo: string, n: number): LogLine[] {
  return Array.from({ length: n }, (_, i) => ({ ts: "2026-12-12T10:00:00.000Z", level: "INFO", text: `${prefixo}${i}` }));
}

function pagina(lines: LogLine[], next_cursor: number, done = false): LogPage {
  return { lines, next_cursor, done };
}

// Responde na ordem dada; depois da última, repete uma página vazia sem avançar o cursor.
function sequencia(respostas: Array<() => Response>) {
  let i = 0;
  return vi.fn(async (_url: string) => (i < respostas.length ? respostas[i++]!() : resposta(pagina([], 0))));
}

const urls = (fetchMock: ReturnType<typeof vi.fn>) => fetchMock.mock.calls.map((c) => String(c[0]));

async function avancar(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useSessionLog", () => {
  it("poll sem novidade não re-renderiza", async () => {
    const fetchMock = sequencia([() => resposta(pagina(linhas("a", 2), 50)), () => resposta(pagina([], 50))]);
    vi.stubGlobal("fetch", fetchMock);
    let renders = 0;
    const { result } = renderHook(
      () => {
        renders++;
        return useSessionLog("k1", true);
      },
      { wrapper },
    );
    await act(async () => {});
    const linhasAntes = result.current.lines;
    await avancar(LOG_POLL_MS);
    // O React pode repetir o render do hook uma vez ao descartar o update; depois disso, polls vazios não rendem mais.
    const antes = renders;
    await avancar(LOG_POLL_MS);
    await avancar(LOG_POLL_MS);
    expect(fetchMock.mock.calls.length).toBe(4);
    expect(renders).toBe(antes);
    expect(result.current.lines).toBe(linhasAntes);
  });

  it("busca do cursor 0 e depois do next_cursor, sem repetir linha", async () => {
    const fetchMock = sequencia([
      () => resposta(pagina(linhas("a", 3), 120)),
      () => resposta(pagina(linhas("b", 2), 200)),
    ]);
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionLog("k 1", true), { wrapper });
    await act(async () => {});
    expect(urls(fetchMock)[0]).toBe("/api/sessions/k%201/log?cursor=0");
    expect(result.current.loaded).toBe(true);
    expect(result.current.lines).toHaveLength(3);
    await avancar(LOG_POLL_MS);
    expect(urls(fetchMock)[1]).toMatch(/\?cursor=120$/);
    expect(result.current.lines.map((l) => l.text)).toEqual(["a0", "a1", "a2", "b0", "b1"]);
    expect(result.current.done).toBe(false);
  });

  it("para em done e mantém as linhas", async () => {
    const fetchMock = sequencia([
      () => resposta(pagina(linhas("a", 3), 120)),
      () => resposta(pagina(linhas("b", 1), 150, true)),
    ]);
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionLog("k1", true), { wrapper });
    await act(async () => {});
    await avancar(LOG_POLL_MS);
    expect(result.current.done).toBe(true);
    expect(result.current.lines).toHaveLength(4);
    const chamadas = fetchMock.mock.calls.length;
    await avancar(3 * LOG_POLL_MS);
    expect(fetchMock.mock.calls.length).toBe(chamadas);
    expect(result.current.lines).toHaveLength(4);
  });

  it("página cheia busca a próxima sem esperar", async () => {
    const fetchMock = sequencia([
      () => resposta(pagina(linhas("a", LOG_PAGE_LINES), 9000)),
      () => resposta(pagina(linhas("b", 5), 9100, true)),
    ]);
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionLog("k1", true), { wrapper });
    await act(async () => {});
    await act(async () => {});
    expect(fetchMock.mock.calls.length).toBe(2);
    expect(urls(fetchMock)[1]).toMatch(/\?cursor=9000$/);
    expect(result.current.lines).toHaveLength(LOG_PAGE_LINES + 5);
    expect(result.current.done).toBe(true);
  });

  it("erro guarda o cursor e o retry continua dele", async () => {
    const fetchMock = sequencia([
      () => resposta(pagina(linhas("a", 2), 50)),
      () => resposta({}, 500),
      () => resposta(pagina(linhas("b", 1), 60)),
    ]);
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionLog("k1", true), { wrapper });
    await act(async () => {});
    await avancar(LOG_POLL_MS);
    expect(result.current.failed).toBe(true);
    expect(result.current.lines).toHaveLength(2);
    const chamadas = fetchMock.mock.calls.length;
    await avancar(3 * LOG_POLL_MS);
    expect(fetchMock.mock.calls.length).toBe(chamadas);
    await act(async () => {
      result.current.retry();
    });
    expect(urls(fetchMock)[chamadas]).toMatch(/\?cursor=50$/);
    expect(result.current.failed).toBe(false);
    expect(result.current.lines.map((l) => l.text)).toEqual(["a0", "a1", "b0"]);
  });

  it("ignora a resposta de outra key", async () => {
    let liberarA: (r: Response) => void = () => {};
    const fetchMock = vi.fn((url: string) =>
      url.startsWith("/api/sessions/A/")
        ? new Promise<Response>((r) => (liberarA = r))
        : Promise.resolve(resposta(pagina(linhas("b", 2), 30))),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ k }) => useSessionLog(k, true), {
      wrapper,
      initialProps: { k: "A" },
    });
    await act(async () => {});
    rerender({ k: "B" });
    await act(async () => {
      liberarA(resposta(pagina(linhas("a", 3), 99)));
    });
    expect(result.current.lines.map((l) => l.text)).toEqual(["b0", "b1"]);
    const primeiraDeB = urls(fetchMock).find((u) => u.startsWith("/api/sessions/B/"));
    expect(primeiraDeB).toBe("/api/sessions/B/log?cursor=0");
  });

  it("sem log não chama a API", async () => {
    const fetchMock = vi.fn(async () => resposta(pagina([], 0, true)));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionLog("k1", false), { wrapper });
    await avancar(3 * LOG_POLL_MS);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ lines: [], done: true, loaded: true, failed: false });
  });

  it("401 para sem failed", async () => {
    const fetchMock = vi.fn(async () => resposta({}, 401));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionLog("k1", true), { wrapper });
    await act(async () => {});
    await avancar(3 * LOG_POLL_MS);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.failed).toBe(false);
  });
});
