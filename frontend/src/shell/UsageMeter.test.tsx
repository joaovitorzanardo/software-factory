import { render, screen } from "@testing-library/react";
import type { HeaderWindow } from "../api/types";
import { UsageMeter } from "./UsageMeter";

function janela(parcial: Partial<HeaderWindow>): HeaderWindow {
  return { utilization: 0.62, resets_at: "2026-12-08T17:30:00Z", alert: false, ...parcial };
}

function medidor(): HTMLElement {
  return screen.getByTestId("usage-meter");
}

describe("UsageMeter", () => {
  it("normal", () => {
    render(<UsageMeter window={janela({})} />);
    expect(medidor()).toHaveTextContent("Claude 62% · resets 17:30");
    expect(medidor()).toHaveAttribute("data-variant", "normal");
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "62");
  });

  it("warning comes from the API flag", () => {
    const { unmount } = render(<UsageMeter window={janela({ utilization: 0.84, alert: true })} />);
    expect(medidor()).toHaveTextContent(/^Claude 84% · resets \d\d:\d\d$/);
    expect(medidor()).toHaveAttribute("data-variant", "warning");
    unmount();
    // Sem o flag da API não há Warning, mesmo acima de 80%: o front não aplica limiar.
    render(<UsageMeter window={janela({ utilization: 0.95, alert: false })} />);
    expect(medidor()).toHaveAttribute("data-variant", "normal");
  });

  it("unavailable without data", () => {
    render(<UsageMeter window={null} />);
    expect(medidor()).toHaveTextContent("Usage unavailable");
    expect(medidor()).toHaveAttribute("data-variant", "unavailable");
    expect(medidor()).not.toHaveTextContent("%");
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });

  it("rounds and clamps", () => {
    const { unmount } = render(<UsageMeter window={janela({ utilization: 0.006 })} />);
    expect(medidor()).toHaveTextContent(/^Claude 1% · /);
    unmount();
    render(<UsageMeter window={janela({ utilization: 1.2 })} />);
    expect(medidor()).toHaveTextContent(/^Claude 100% · /);
    const barra = screen.getByRole("meter");
    expect(barra).toHaveAttribute("aria-valuenow", "100");
    expect(barra.firstElementChild).toHaveStyle({ width: "100%" });
  });
});
