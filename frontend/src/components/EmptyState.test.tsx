import { render, screen } from "@testing-library/react";
import { EmptyState } from "./EmptyState";
import { Button } from "./Button";

describe("EmptyState", () => {
  it("renders title, description and action", () => {
    const { container } = render(
      <EmptyState title="No issues yet" description="Add a label." action={<Button>Open in Linear</Button>} />,
    );
    expect(screen.getByRole("heading", { name: "No issues yet" })).toBeInTheDocument();
    expect(screen.getByText("Add a label.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open in Linear" })).toBeInTheDocument();
    expect(container.querySelector("[aria-hidden='true']")).toBeInTheDocument();
  });
});
