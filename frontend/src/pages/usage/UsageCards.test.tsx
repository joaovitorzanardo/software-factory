import { render, screen } from "@testing-library/react";
import { usageFixture } from "./fixtures";
import { UsageCards } from "./UsageCards";

describe("UsageCards", () => {
  it("shows the four cards", () => {
    render(<UsageCards cards={usageFixture.cards} />);
    expect(screen.getByText("Est. cost")).toBeInTheDocument();
    expect(screen.getByText("$412.80")).toBeInTheDocument();
    expect(screen.getByText("24.8M tokens")).toBeInTheDocument();
    expect(screen.getByText("Cost per merged issue")).toBeInTheDocument();
    expect(screen.getByText("$22.93")).toBeInTheDocument();
    expect(screen.getByText("18 merged")).toBeInTheDocument();
    expect(screen.getByText("Median cost per issue")).toBeInTheDocument();
    expect(screen.getByText("$14.10")).toBeInTheDocument();
    expect(screen.getByText("mean $17.20 · 24 issues")).toBeInTheDocument();
    expect(screen.getByText("Claude window")).toBeInTheDocument();
    expect(screen.getByText("62%")).toBeInTheDocument();
    expect(screen.getByText("resets 14:30 · alert at 80%")).toBeInTheDocument();
    const meter = screen.getByRole("meter", { name: "Claude 5h window" });
    expect(meter).toHaveAttribute("aria-valuenow", "62");
    expect(meter.firstElementChild).toHaveAttribute("data-alert", "false");
  });

  it("marks the bar when the window is in alert", () => {
    const { window } = usageFixture.cards;
    render(<UsageCards cards={{ ...usageFixture.cards, window: { ...window!, alert: true } }} />);
    expect(screen.getByRole("meter").firstElementChild).toHaveAttribute("data-alert", "true");
  });

  it("shows unavailable when there is no window", () => {
    render(<UsageCards cards={{ ...usageFixture.cards, window: null }} />);
    expect(screen.getByText("Usage unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
    expect(screen.getByText("Claude window").parentElement).toHaveTextContent("—");
  });

  it("shows dashes and zeros without cost data", () => {
    const { cost } = usageFixture.cards;
    render(
      <UsageCards
        cards={{
          cost: { ...cost, cost_usd: null, total: 0 },
          cost_per_merged_issue: { cost_usd: null, merged: 0 },
          cost_per_issue: { median_usd: null, mean_usd: null, issues: 0 },
          window: null,
        }}
      />,
    );
    expect(screen.getAllByText("—")).toHaveLength(4);
    expect(screen.getByText("0 tokens")).toBeInTheDocument();
    expect(screen.getByText("0 merged")).toBeInTheDocument();
    expect(screen.getByText("0 issues")).toBeInTheDocument();
    expect(screen.queryByText(/mean/)).not.toBeInTheDocument();
  });
});
