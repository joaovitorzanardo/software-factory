import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StopDialog } from "./StopDialog";

function montar(busy = false) {
  const onConfirm = vi.fn();
  const onCancel = vi.fn();
  render(<StopDialog open issueRef="COM-89" busy={busy} onConfirm={onConfirm} onCancel={onCancel} />);
  return { onConfirm, onCancel, dialogo: screen.getByRole("dialog", { name: "Stop COM-89?" }) };
}

describe("StopDialog", () => {
  it("shows title, description and buttons", () => {
    const { dialogo } = montar();
    expect(
      within(dialogo).getByText(
        "Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume.",
      ),
    ).toBeInTheDocument();
    expect(within(dialogo).getAllByRole("button").map((b) => b.textContent)).toEqual(["Cancel", "Stop"]);
  });

  it("Esc and Cancel cancel without confirming", async () => {
    const { onConfirm, onCancel, dialogo } = montar();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(dialogo).getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(2);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("confirms with Stop", async () => {
    const { onConfirm, dialogo } = montar();
    await userEvent.click(within(dialogo).getByRole("button", { name: "Stop" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("busy blocks Esc and marks Stop as busy", async () => {
    const { onCancel, dialogo } = montar(true);
    await userEvent.keyboard("{Escape}");
    expect(onCancel).not.toHaveBeenCalled();
    expect(within(dialogo).getByRole("button", { name: "Stop" })).toHaveAttribute("aria-busy", "true");
  });
});
