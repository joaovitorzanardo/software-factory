import { render, screen, act, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ToastProvider, useToast, type ToastInput } from "./Toast";

function Harness({ toasts }: { toasts: Record<string, ToastInput> }) {
  const { show } = useToast();
  return (
    <>
      {Object.entries(toasts).map(([nome, t]) => (
        <button key={nome} onClick={() => show(t)}>
          {nome}
        </button>
      ))}
    </>
  );
}

function montar(toasts: Record<string, ToastInput>) {
  render(
    <ToastProvider>
      <Harness toasts={toasts} />
    </ToastProvider>,
  );
}

describe("Toast", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const avancar = (ms: number) => act(() => void vi.advanceTimersByTime(ms));

  it("saved", async () => {
    montar({ go: { kind: "saved", message: "Saved" } });
    await userEvent.click(screen.getByText("go"));
    const toast = screen.getByRole("status");
    expect(toast).toHaveTextContent("Saved");
    expect(toast).toHaveAttribute("data-kind", "saved");
    avancar(5000);
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("error with retry", async () => {
    const onClick = vi.fn();
    montar({ go: { kind: "error", message: "Couldn't save. Check your connection.", action: { label: "Retry", onClick } } });
    await userEvent.click(screen.getByText("go"));
    expect(screen.getByRole("alert")).toHaveAttribute("data-kind", "error");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("pauses on hover", async () => {
    montar({ go: { kind: "saved", message: "Saved" } });
    await userEvent.click(screen.getByText("go"));
    const toast = screen.getByRole("status");
    fireEvent.pointerEnter(toast);
    avancar(6000);
    expect(screen.getByRole("status")).toBeInTheDocument();
    fireEvent.pointerLeave(toast);
    avancar(4900);
    expect(screen.getByRole("status")).toBeInTheDocument();
    avancar(100);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("pauses while focused, and hover and focus are independent", async () => {
    montar({ go: { kind: "saved", message: "Saved", action: { label: "Undo", onClick: () => {} } } });
    await userEvent.click(screen.getByText("go"));
    const toast = screen.getByRole("status");
    const undo = screen.getByRole("button", { name: "Undo" });
    act(() => undo.focus());
    fireEvent.pointerEnter(toast);
    fireEvent.pointerLeave(toast);
    avancar(6000);
    expect(screen.getByRole("status")).toBeInTheDocument();
    act(() => undo.blur());
    avancar(5000);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("stacks toasts with independent actions", async () => {
    const a = vi.fn();
    const b = vi.fn();
    montar({
      one: { kind: "saved", message: "First", action: { label: "Undo", onClick: a } },
      two: { kind: "error", message: "Second", action: { label: "Retry", onClick: b } },
    });
    await userEvent.click(screen.getByText("one"));
    await userEvent.click(screen.getByText("two"));
    expect(screen.getByText("First")).toBeInTheDocument();
    expect(screen.getByText("Second")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(a).toHaveBeenCalledTimes(1);
    expect(b).not.toHaveBeenCalled();
    expect(screen.queryByText("First")).not.toBeInTheDocument();
    expect(screen.getByText("Second")).toBeInTheDocument();
  });

  it("a new toast does not restart the others' timers", async () => {
    montar({
      one: { kind: "saved", message: "First" },
      two: { kind: "saved", message: "Second" },
    });
    await userEvent.click(screen.getByText("one"));
    avancar(3000);
    await userEvent.click(screen.getByText("two"));
    avancar(2000);
    expect(screen.queryByText("First")).not.toBeInTheDocument();
    expect(screen.getByText("Second")).toBeInTheDocument();
  });

  it("custom duration", async () => {
    montar({ go: { kind: "saved", message: "Saved", durationMs: 1000 } });
    await userEvent.click(screen.getByText("go"));
    avancar(900);
    expect(screen.getByText("Saved")).toBeInTheDocument();
    avancar(200);
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("infinite duration never closes by itself", async () => {
    montar({ go: { kind: "error", message: "Stays", durationMs: Number.POSITIVE_INFINITY } });
    await userEvent.click(screen.getByText("go"));
    avancar(60 * 60_000);
    expect(screen.getByText("Stays")).toBeInTheDocument();
  });

  it("show is stable across renders", async () => {
    const vistos: unknown[] = [];
    function Espia() {
      const { show } = useToast();
      vistos.push(show);
      return <button onClick={() => show({ kind: "saved", message: "x" })}>go</button>;
    }
    render(
      <ToastProvider>
        <Espia />
      </ToastProvider>,
    );
    await userEvent.click(screen.getByText("go"));
    await userEvent.click(screen.getByText("go"));
    expect(new Set(vistos).size).toBe(1);
  });

  it("throws outside the provider", () => {
    const erro = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Harness toasts={{}} />)).toThrow("useToast fora do ToastProvider");
    erro.mockRestore();
  });
});
