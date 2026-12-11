import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import { issuesFixture, usageFixture } from "./fixtures";
import { USAGE_POLL_MS, useUsageData } from "./useUsageData";

const wrapper = ({ children }: { children: ReactNode }) => <AuthProvider>{children}</AuthProvider>;

function resposta(corpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

function rota(url: string, usage = usageFixture, issues = issuesFixture): Response {
  return resposta(url.startsWith("/api/usage/issues") ? issues : usage);
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useUsageData", () => {
  it("loads both routes", async () => {
    const fetchMock = vi.fn(async (url: string) => rota(url));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useUsageData(new URLSearchParams("period=14d&project=p1")), { wrapper });
    await act(async () => {});
    const urls = fetchMock.mock.calls.map((c) => c[0]);
    expect(urls).toContain("/api/usage?period=14d&project=p1");
    expect(urls).toContain("/api/usage/issues?period=14d&project=p1&page_size=5");
    expect(result.current.data).toEqual({ usage: usageFixture, issues: issuesFixture });
    expect(result.current.failed).toBe(false);
  });

  it("drops page", async () => {
    const fetchMock = vi.fn(async (url: string) => rota(url));
    vi.stubGlobal("fetch", fetchMock);
    renderHook(() => useUsageData(new URLSearchParams("period=14d&page=3")), { wrapper });
    await act(async () => {});
    expect(fetchMock.mock.calls.length).toBe(2);
    for (const [url] of fetchMock.mock.calls) expect(url).not.toContain("page=");
  });

  it("does not show the previous query's data", async () => {
    const novoUsage = { ...usageFixture, summary: "novo" };
    let liberar: (r: Response) => void = () => {};
    const fetchMock = vi.fn((url: string) => {
      if (url.includes("period=today")) {
        return new Promise<Response>((r) => {
          if (url.startsWith("/api/usage/issues")) r(rota(url, novoUsage));
          else liberar = r;
        });
      }
      return Promise.resolve(rota(url));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ q }) => useUsageData(new URLSearchParams(q)), {
      wrapper,
      initialProps: { q: "period=14d" },
    });
    await act(async () => {});
    expect(result.current.data?.usage).toEqual(usageFixture);
    rerender({ q: "period=today" });
    expect(result.current.data).toBeNull();
    await act(async () => {
      liberar(rota("/api/usage", novoUsage));
    });
    expect(result.current.data?.usage.summary).toBe("novo");
  });

  it("keeps data when polling fails", async () => {
    vi.useFakeTimers();
    let n = 0;
    const fetchMock = vi.fn(async (url: string) => (n++ < 2 ? rota(url) : resposta({}, 500)));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useUsageData(new URLSearchParams("period=14d")), { wrapper });
    await act(async () => {});
    expect(result.current.failed).toBe(false);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(USAGE_POLL_MS);
    });
    expect(result.current.data).not.toBeNull();
    expect(result.current.failed).toBe(true);
  });

  it("401 is not a failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => resposta({}, 401)));
    const { result } = renderHook(() => useUsageData(new URLSearchParams("period=14d")), { wrapper });
    await act(async () => {});
    expect(result.current.failed).toBe(false);
    expect(result.current.data).toBeNull();
  });

  it("does not count a previous query's failure as failed", async () => {
    let travar = false;
    const fetchMock = vi.fn(() =>
      travar ? new Promise<Response>(() => {}) : Promise.resolve(resposta({}, 500)),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ q }) => useUsageData(new URLSearchParams(q)), {
      wrapper,
      initialProps: { q: "period=14d" },
    });
    await act(async () => {});
    expect(result.current.failed).toBe(true);
    travar = true;
    rerender({ q: "period=today" });
    expect(result.current.failed).toBe(false);
    expect(result.current.data).toBeNull();
  });
});
