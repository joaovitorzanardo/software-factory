import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import { DETAIL, SESSION_AI } from "./fixtures";
import type { ExecutionDetailResponse } from "./types";
import { IDLE_POLL_MS, LIVE_POLL_MS, useElapsed, useExecutionDetail, useSessionDetail } from "./useExecutionDetail";

const wrapper = ({ children }: { children: ReactNode }) => <AuthProvider>{children}</AuthProvider>;

function resposta(corpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

// Detalhe sem nada rodando: nem estado vivo, nem etapa ou tentativa running.
const PARADO: ExecutionDetailResponse = {
  ...DETAIL,
  header: {
    ...DETAIL.header,
    state: "merged",
    steps: DETAIL.header.steps.map((s) => ({ ...s, status: "done" })),
  },
  runs: DETAIL.runs.map((r) => ({
    ...r,
    status: "done",
    attempts: r.attempts.map((a) => ({ ...a, status: "failed" })),
  })),
};

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useExecutionDetail", () => {
  it("loads the detail by ref", async () => {
    const fetchMock = vi.fn(async (_url: string) => resposta(DETAIL));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useExecutionDetail("COM-89"), { wrapper });
    await act(async () => {});
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/executions/COM-89");
    expect(result.current.data).toEqual(DETAIL);
    expect(result.current.notFound).toBe(false);
    expect(result.current.failed).toBe(false);
  });

  it("polls every 5 s while running", async () => {
    const fetchMock = vi.fn(async () => resposta(DETAIL));
    vi.stubGlobal("fetch", fetchMock);
    renderHook(() => useExecutionDetail("COM-89"), { wrapper });
    await act(async () => {});
    const antes = fetchMock.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(fetchMock.mock.calls.length).toBe(antes + 1);
  });

  it("polls every 30 s when nothing is running", async () => {
    const parado = vi.fn(async () => resposta(PARADO));
    vi.stubGlobal("fetch", parado);
    renderHook(() => useExecutionDetail("COM-90"), { wrapper });
    await act(async () => {});
    const base = parado.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(parado.mock.calls.length).toBe(base);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(IDLE_POLL_MS - LIVE_POLL_MS);
    });
    expect(parado.mock.calls.length).toBe(base + 1);
  });

  it("does not show the previous ref's data", async () => {
    let liberar: (r: Response) => void = () => {};
    const fetchMock = vi.fn((url: string) =>
      url.endsWith("COM-90") ? new Promise<Response>((r) => (liberar = r)) : Promise.resolve(resposta(DETAIL)),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ ref }) => useExecutionDetail(ref), {
      wrapper,
      initialProps: { ref: "COM-89" },
    });
    await act(async () => {});
    expect(result.current.data).toEqual(DETAIL);
    rerender({ ref: "COM-90" });
    expect(result.current.data).toBeNull();
    await act(async () => {
      liberar(resposta({ ...DETAIL, header: { ...DETAIL.header, identifier: "COM-90" } }));
    });
    expect(result.current.data?.header.identifier).toBe("COM-90");
  });

  it("flags 404 as notFound, also after a good load", async () => {
    let n = 0;
    const fetchMock = vi.fn(async () => (n++ === 0 ? resposta(DETAIL) : resposta({ error: "not_found" }, 404)));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useExecutionDetail("COM-89"), { wrapper });
    await act(async () => {});
    expect(result.current.data).toEqual(DETAIL);
    expect(result.current.notFound).toBe(false);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(result.current.data).toBeNull();
    expect(result.current.notFound).toBe(true);
    expect(result.current.failed).toBe(false);
  });

  it("keeps data and flags failed on 500", async () => {
    let n = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => (n++ === 0 ? resposta(DETAIL) : resposta({}, 500))),
    );
    const { result } = renderHook(() => useExecutionDetail("COM-89"), { wrapper });
    await act(async () => {});
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(result.current.data).toEqual(DETAIL);
    expect(result.current.failed).toBe(true);
    expect(result.current.notFound).toBe(false);
  });

  it("401 does not flag failed", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => resposta({}, 401)));
    const { result } = renderHook(() => useExecutionDetail("COM-89"), { wrapper });
    await act(async () => {});
    expect(result.current.failed).toBe(false);
    expect(result.current.notFound).toBe(false);
  });
});

describe("useSessionDetail", () => {
  it("is null without a key and does not fetch", async () => {
    const fetchMock = vi.fn(async () => resposta(SESSION_AI));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useSessionDetail(null, LIVE_POLL_MS), { wrapper });
    await act(async () => {});
    expect(result.current).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("loads by key and never shows another key's session", async () => {
    let liberar: (r: Response) => void = () => {};
    const fetchMock = vi.fn((url: string) =>
      url === "/api/sessions/k2" ? new Promise<Response>((r) => (liberar = r)) : Promise.resolve(resposta(SESSION_AI)),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ key }) => useSessionDetail(key, LIVE_POLL_MS), {
      wrapper,
      initialProps: { key: "k1" as string | null },
    });
    await act(async () => {});
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/sessions/k1");
    expect(result.current).toEqual(SESSION_AI);
    rerender({ key: "k2" });
    expect(result.current).toBeNull();
    await act(async () => {
      liberar(resposta({ ...SESSION_AI, key: "k2" }));
    });
    expect(result.current?.key).toBe("k2");
  });
});

describe("useSessionDetail com erro", () => {
  it("mantém o último dado da mesma key quando o polling falha", async () => {
    let n = 0;
    vi.stubGlobal("fetch", vi.fn(async () => (n++ === 0 ? resposta(SESSION_AI) : resposta({}, 500))));
    const { result } = renderHook(() => useSessionDetail("k1", LIVE_POLL_MS), { wrapper });
    await act(async () => {});
    expect(result.current).toEqual(SESSION_AI);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(result.current).toEqual(SESSION_AI);
  });

  it("nunca mostra o dado de outra key após erro", async () => {
    let n = 0;
    vi.stubGlobal("fetch", vi.fn(async () => (n++ === 0 ? resposta(SESSION_AI) : resposta({}, 500))));
    const { result, rerender } = renderHook(({ key }) => useSessionDetail(key, LIVE_POLL_MS), {
      wrapper,
      initialProps: { key: "k1" },
    });
    await act(async () => {});
    rerender({ key: "k2" });
    await act(async () => {});
    expect(result.current).toBeNull();
  });
});

describe("useElapsed", () => {
  it("adds the elapsed time while running and resets when seconds changes", async () => {
    const { result, rerender } = renderHook(({ s, r }) => useElapsed(s, r), {
      initialProps: { s: 10 as number | null, r: true },
    });
    expect(result.current).toBe(10);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(result.current).toBe(13);
    rerender({ s: 20, r: true });
    expect(result.current).toBe(20);
    rerender({ s: 20, r: false });
    expect(result.current).toBe(20);
  });

  it("returns null for null seconds", () => {
    const { result } = renderHook(() => useElapsed(null, true));
    expect(result.current).toBeNull();
  });
});
