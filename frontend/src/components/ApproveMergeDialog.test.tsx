import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApproveMergeDialog } from "./ApproveMergeDialog";

function montar() {
  const onConfirm = vi.fn();
  const onCancel = vi.fn();
  render(
    <ApproveMergeDialog
      open
      issueRef="COM-89"
      files={["CLAUDE.md", ".factory.toml"]}
      shaShort="a1b2c3d"
      busy={false}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />,
  );
  return { onConfirm, onCancel, dialogo: screen.getByRole("dialog", { name: "Approve merge of COM-89?" }) };
}

describe("ApproveMergeDialog", () => {
  it("lists sensitive files and the commit", () => {
    const { dialogo } = montar();
    expect(
      within(dialogo).getByText("The review approved this PR, but it changes sensitive files:"),
    ).toBeInTheDocument();
    expect(within(dialogo).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["CLAUDE.md", ".factory.toml"]);
    expect(
      within(dialogo).getByText((_, el) => el?.tagName === "P" && el.textContent === "Merges commit a1b2c3d with squash."),
    ).toBeInTheDocument();
  });

  it("confirms with Approve merge and cancels with Cancel", async () => {
    const { onConfirm, onCancel, dialogo } = montar();
    await userEvent.click(within(dialogo).getByRole("button", { name: "Approve merge" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    await userEvent.click(within(dialogo).getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
