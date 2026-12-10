import { render, screen } from "@testing-library/react";
import { Alert } from "./Alert";
import { Button } from "./Button";

describe("Alert", () => {
  it("danger", () => {
    render(<Alert tone="danger" title="Temporal is unreachable" description="Check the worker." />);
    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveAttribute("data-tone", "danger");
    expect(alerta).toHaveTextContent("Temporal is unreachable");
    expect(alerta).toHaveTextContent("Check the worker.");
  });

  it.each(["danger", "attention"] as const)("%s uses role alert", (tone) => {
    render(<Alert tone={tone} title="T" />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it.each(["info", "success"] as const)("%s uses role status", (tone) => {
    render(<Alert tone={tone} title="T" />);
    expect(screen.getByRole("status")).toHaveAttribute("data-tone", tone);
  });

  it("renders the action", () => {
    render(<Alert tone="info" title="T" action={<Button>Retry</Button>} />);
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
