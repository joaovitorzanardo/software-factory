import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LiveTimer, formatElapsed } from "./LiveTimer";

describe("formatElapsed", () => {
  it("formats", () => {
    expect(formatElapsed(7)).toBe("0:07");
    expect(formatElapsed(724)).toBe("12:04");
    expect(formatElapsed(3600)).toBe("1:00:00");
    expect(formatElapsed(3725)).toBe("1:02:05");
    expect(formatElapsed(-3)).toBe("0:00");
  });
});

describe("LiveTimer", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("ticks", () => {
    render(<LiveTimer seconds={724} />);
    expect(screen.getByText("12:04")).toBeInTheDocument();
    expect(screen.getByTestId("live-dot")).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByText("12:06")).toBeInTheDocument();
  });

  it("resyncs", () => {
    const { rerender } = render(<LiveTimer seconds={724} />);
    act(() => {
      vi.advanceTimersByTime(3000);
    });
    rerender(<LiveTimer seconds={800} />);
    expect(screen.getByText("13:20")).toBeInTheDocument();
  });

  it("stops ticking on unmount", () => {
    const { unmount } = render(<LiveTimer seconds={1} />);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
