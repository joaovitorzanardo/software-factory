import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { KpiCard } from "./KpiCard";

describe("KpiCard", () => {
  it("trend up", () => {
    render(<KpiCard label="Active issues" value="12" detail="3 vs last week" trend="up" />);
    expect(screen.getByText("Active issues")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("↑ 3 vs last week")).toBeInTheDocument();
  });

  it("trend down", () => {
    render(<KpiCard label="Cost" value="$1.00" detail="6% vs last week" trend="down" />);
    expect(screen.getByText("↓ 6% vs last week")).toBeInTheDocument();
  });

  it("no trend, no arrow", () => {
    render(<KpiCard label="Cost" value="1" detail="all time" />);
    expect(screen.getByText("all time")).toBeInTheDocument();
  });

  it("null value", () => {
    render(<KpiCard label="Cost" value={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("variants and children", () => {
    const { container, rerender } = render(<KpiCard label="A" value="1" />);
    expect(container.firstElementChild).toHaveAttribute("data-variant", "metric");
    for (const v of ["metric", "total", "stat"] as const) {
      rerender(<KpiCard variant={v} label="A" value="1"><i>barra</i></KpiCard>);
      expect(container.firstElementChild).toHaveAttribute("data-variant", v);
      expect(screen.getByText("barra")).toBeInTheDocument();
    }
  });
});
