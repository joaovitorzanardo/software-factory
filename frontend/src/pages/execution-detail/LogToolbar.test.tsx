import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LogToolbar } from "./LogToolbar";

type Props = React.ComponentProps<typeof LogToolbar>;

function live(over: Partial<NonNullable<Props["live"]>> = {}): NonNullable<Props["live"]> {
  return {
    seconds: 42,
    paused: false,
    newLines: 0,
    autoScroll: true,
    onPause: () => {},
    onResume: () => {},
    onAutoScroll: () => {},
    ...over,
  };
}

function props(over: Partial<Props> = {}): Props {
  return {
    tab: "all",
    counts: { all: 7, info: 7, error: 0 },
    onTab: () => {},
    query: "",
    onQuery: () => {},
    live: live(),
    canCopy: true,
    onCopy: () => {},
    downloadHref: "/api/sessions/s-1/log/download",
    ...over,
  };
}

describe("LogToolbar", () => {
  it("abas mostram as contagens e marcam a ativa", () => {
    const onTab = vi.fn();
    render(<LogToolbar {...props({ onTab })} />);
    expect(screen.getByRole("group", { name: "Log level" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All 7" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Info 7" })).toHaveAttribute("aria-pressed", "false");
    const erro = screen.getByRole("button", { name: "Error 0" });
    expect(erro).not.toHaveAttribute("data-alert");
    fireEvent.click(screen.getByRole("button", { name: "Info 7" }));
    expect(onTab).toHaveBeenCalledWith("info");
  });

  it("Error com contagem marca o alerta", () => {
    render(<LogToolbar {...props({ counts: { all: 8, info: 7, error: 1 } })} />);
    expect(screen.getByRole("button", { name: "Error 1" })).toHaveAttribute("data-alert");
  });

  it("busca avisa o texto digitado", () => {
    const onQuery = vi.fn();
    render(<LogToolbar {...props({ onQuery })} />);
    const busca = screen.getByRole("searchbox", { name: "Filter logs" });
    expect(busca).toHaveAttribute("placeholder", "Filter logs…");
    fireEvent.change(busca, { target: { value: "refund" } });
    expect(onQuery).toHaveBeenCalledWith("refund");
  });

  it("ao vivo mostra timer, Pause e Auto-scroll marcado", () => {
    const onPause = vi.fn();
    const onAutoScroll = vi.fn();
    render(<LogToolbar {...props({ live: live({ onPause, onAutoScroll }) })} />);
    expect(screen.getByTestId("live-dot")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "❚❚ Pause" }));
    expect(onPause).toHaveBeenCalledTimes(1);
    const auto = screen.getByRole("checkbox", { name: "Auto-scroll" });
    expect(auto).toBeChecked();
    fireEvent.click(auto);
    expect(onAutoScroll).toHaveBeenCalledWith(false);
  });

  it("pausado mostra a contagem e Resume", () => {
    const onResume = vi.fn();
    render(<LogToolbar {...props({ live: live({ paused: true, newLines: 14, autoScroll: false, onResume }) })} />);
    expect(screen.getByText("Paused · 14 new lines")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "❚❚ Pause" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(onResume).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("checkbox", { name: "Auto-scroll" })).not.toBeChecked();
  });

  it("concluída não tem timer, Pause nem Auto-scroll", () => {
    render(<LogToolbar {...props({ live: null })} />);
    expect(screen.queryByTestId("live-dot")).toBeNull();
    expect(screen.queryByRole("button", { name: "❚❚ Pause" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Auto-scroll" })).toBeNull();
  });

  it("Download aponta para a rota e Copy respeita canCopy", () => {
    const onCopy = vi.fn();
    const { rerender } = render(<LogToolbar {...props({ onCopy })} />);
    const link = screen.getByRole("link", { name: "Download ⤓" });
    expect(link).toHaveAttribute("href", "/api/sessions/s-1/log/download");
    expect(link).toHaveAttribute("download");
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(onCopy).toHaveBeenCalledTimes(1);

    rerender(<LogToolbar {...props({ onCopy, canCopy: false, downloadHref: null })} />);
    expect(screen.getByRole("button", { name: "Copy" })).toBeDisabled();
    expect(screen.queryByRole("link", { name: "Download ⤓" })).toBeNull();
  });
});
