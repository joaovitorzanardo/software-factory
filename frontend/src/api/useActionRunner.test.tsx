import { act, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { ToastProvider } from "../components/Toast";
import { ApiError, UnauthorizedError } from "./client";
import { useActionRunner, type ActionSpec } from "./useActionRunner";

const wrapper = ({ children }: { children: ReactNode }) => <ToastProvider>{children}</ToastProvider>;

function spec(send: ActionSpec["send"], extra: Partial<ActionSpec> = {}): ActionSpec {
  return { send, saved: "Answer posted", failed: "Couldn't post the answer", ...extra };
}

describe("useActionRunner", () => {
  it("sucesso mostra o toast Saved e chama onSuccess", async () => {
    const onSuccess = vi.fn();
    const { result } = renderHook(() => useActionRunner(), { wrapper });
    let ok = false;
    await act(async () => {
      ok = await result.current.run(spec(() => Promise.resolve(), { onSuccess }));
    });
    expect(ok).toBe(true);
    expect(onSuccess).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("status")).toHaveTextContent("Answer posted");
  });

  it("busy durante o envio e segundo run ignorado", async () => {
    let resolver: () => void = () => {};
    const send = vi.fn(() => new Promise<void>((r) => (resolver = r)));
    const { result } = renderHook(() => useActionRunner(), { wrapper });
    let primeiro!: Promise<boolean>;
    act(() => {
      primeiro = result.current.run(spec(send));
    });
    expect(result.current.busy).toBe(true);
    let segundo = true;
    await act(async () => {
      segundo = await result.current.run(spec(send));
    });
    expect(segundo).toBe(false);
    expect(send).toHaveBeenCalledTimes(1);
    await act(async () => {
      resolver();
      await primeiro;
    });
    expect(result.current.busy).toBe(false);
  });

  it("erro mostra toast Error com Retry que reenvia", async () => {
    const send = vi.fn().mockRejectedValueOnce(new ApiError(502)).mockResolvedValueOnce(undefined);
    const { result } = renderHook(() => useActionRunner(), { wrapper });
    let ok = true;
    await act(async () => {
      ok = await result.current.run(spec(send));
    });
    expect(ok).toBe(false);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't post the answer");
    await act(async () => {
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    });
    expect(send).toHaveBeenCalledTimes(2);
  });

  it("409 chama onConflict", async () => {
    const onConflict = vi.fn();
    const { result } = renderHook(() => useActionRunner(), { wrapper });
    await act(async () => {
      await result.current.run(spec(() => Promise.reject(new ApiError(409)), { onConflict }));
    });
    expect(onConflict).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("401 não mostra toast", async () => {
    const { result } = renderHook(() => useActionRunner(), { wrapper });
    let ok = true;
    await act(async () => {
      ok = await result.current.run(spec(() => Promise.reject(new UnauthorizedError())));
    });
    expect(ok).toBe(false);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(result.current.busy).toBe(false);
  });
});
