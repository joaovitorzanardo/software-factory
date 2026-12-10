import { act, renderHook } from "@testing-library/react";
import { usePolling } from "./usePolling";

afterEach(() => {
  vi.useRealTimers();
});

describe("usePolling", () => {
  it("loads, then reloads every interval", async () => {
    vi.useFakeTimers();
    const load = vi.fn().mockResolvedValue("x");
    const { result } = renderHook(() => usePolling(load, 30000));
    await act(async () => {});
    expect(load).toHaveBeenCalledTimes(1);
    expect(result.current.data).toBe("x");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("keeps the last data when a load fails", async () => {
    vi.useFakeTimers();
    const load = vi.fn().mockResolvedValueOnce("x").mockRejectedValueOnce(new Error("falhou"));
    const { result } = renderHook(() => usePolling(load, 1000));
    await act(async () => {});
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.data).toBe("x");
    expect(result.current.error).toBeInstanceOf(Error);
  });

  it("aborts on unmount", async () => {
    vi.useFakeTimers();
    let sinal: AbortSignal | undefined;
    const load = vi.fn((s: AbortSignal) => {
      sinal = s;
      return new Promise<string>(() => {});
    });
    const { unmount } = renderHook(() => usePolling(load, 30000));
    await act(async () => {});
    expect(sinal?.aborted).toBe(false);
    unmount();
    expect(sinal?.aborted).toBe(true);
  });
});
