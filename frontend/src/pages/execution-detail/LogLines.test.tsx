import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LOG_LINES_TESTS } from "./fixtures";
import { LogLines } from "./LogLines";

function props(over: Partial<React.ComponentProps<typeof LogLines>> = {}) {
  return {
    lines: LOG_LINES_TESTS,
    empty: null,
    live: true,
    autoScroll: true,
    onUserScrollUp: () => {},
    ...over,
  };
}

function setMedidas(el: HTMLElement, m: { scrollHeight?: number; clientHeight?: number }) {
  for (const [k, v] of Object.entries(m)) {
    Object.defineProperty(el, k, { configurable: true, value: v });
  }
}

describe("LogLines", () => {
  it("lista rolável é alcançável pelo teclado", () => {
    render(<LogLines {...props()} />);
    expect(screen.getByRole("log")).toHaveAttribute("tabindex", "0");
  });

  it("mostra hora, nível e mensagem de cada linha", () => {
    render(<LogLines {...props()} />);
    expect(screen.getByText("14:31:09")).toBeInTheDocument();
    expect(screen.getAllByText("INFO")).toHaveLength(6);
    expect(screen.getByText("RUN")).toHaveAttribute("data-tone", "running");
    expect(screen.getByText("PASS  cart/cart.test.ts (12 tests) 1.2s", { normalizer: (s) => s })).toBeInTheDocument();
  });

  it("LiveDot só na última linha RUN ao vivo", () => {
    const { rerender } = render(<LogLines {...props()} />);
    expect(screen.getAllByTestId("live-dot")).toHaveLength(1);
    rerender(<LogLines {...props({ live: false })} />);
    expect(screen.queryByTestId("live-dot")).toBeNull();
  });

  it("estado vazio substitui a lista", () => {
    render(<LogLines {...props({ empty: "No log lines yet.", lines: [] })} />);
    expect(screen.getByText("No log lines yet.")).toBeVisible();
    expect(screen.queryByRole("log")).toBeNull();
  });

  it("rola até o fim com auto-scroll", () => {
    const { rerender } = render(<LogLines {...props({ lines: LOG_LINES_TESTS.slice(0, 3) })} />);
    const log = screen.getByRole("log");
    setMedidas(log, { scrollHeight: 1000 });
    rerender(<LogLines {...props({ lines: LOG_LINES_TESTS.slice(0, 4) })} />);
    expect(log.scrollTop).toBe(1000);

    log.scrollTop = 0;
    rerender(<LogLines {...props({ lines: LOG_LINES_TESTS.slice(0, 5), autoScroll: false })} />);
    expect(log.scrollTop).toBe(0);
  });

  it("troca de linhas com o mesmo tamanho também rola até o fim", () => {
    const { rerender } = render(<LogLines {...props({ lines: LOG_LINES_TESTS.slice(0, 3) })} />);
    const log = screen.getByRole("log");
    setMedidas(log, { scrollHeight: 1000 });
    log.scrollTop = 0;
    rerender(<LogLines {...props({ lines: LOG_LINES_TESTS.slice(1, 4) })} />);
    expect(log.scrollTop).toBe(1000);
  });

  it("rolar para cima avisa", () => {
    const onUserScrollUp = vi.fn();
    render(<LogLines {...props({ autoScroll: false, onUserScrollUp })} />);
    const log = screen.getByRole("log");
    setMedidas(log, { scrollHeight: 1000, clientHeight: 540 });
    log.scrollTop = 100;
    fireEvent.scroll(log);
    expect(onUserScrollUp).toHaveBeenCalledTimes(1);

    log.scrollTop = 450;
    fireEvent.scroll(log);
    expect(onUserScrollUp).toHaveBeenCalledTimes(1);
  });
});
