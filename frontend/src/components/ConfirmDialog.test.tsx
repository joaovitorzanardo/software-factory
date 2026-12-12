import { useState } from "react";
import { render, screen, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmDialog } from "./ConfirmDialog";

type HarnessProps = { onCancel?: () => void; onConfirm?: () => void; busy?: boolean; tone?: "primary" | "danger" };

function Harness({ onCancel = () => {}, onConfirm = () => {}, busy, tone = "danger" }: HarnessProps) {
  const [aberto, setAberto] = useState(false);
  return (
    <>
      <button onClick={() => setAberto(true)}>Open</button>
      <ConfirmDialog
        open={aberto}
        title="Stop COM-89?"
        description="Pauses the run."
        confirmLabel="Stop"
        tone={tone}
        busy={busy}
        onConfirm={onConfirm}
        onCancel={() => {
          onCancel();
          setAberto(false);
        }}
      >
        <ConfirmDialog.MonoList items={["CLAUDE.md", ".factory.toml"]} />
      </ConfirmDialog>
    </>
  );
}

async function abrir() {
  await userEvent.click(screen.getByRole("button", { name: "Open" }));
}

describe("ConfirmDialog", () => {
  it("describes the dialog by description and children", async () => {
    render(
      <ConfirmDialog open title="T" description="D" confirmLabel="Stop" tone="primary" onConfirm={() => {}} onCancel={() => {}}>
        <span>Extra detail</span>
      </ConfirmDialog>,
    );
    expect(screen.getByRole("dialog")).toHaveAccessibleDescription("D Extra detail");
  });

  it("closed renders nothing", () => {
    render(<Harness />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("open", async () => {
    render(<Harness />);
    await abrir();
    const dialogo = screen.getByRole("dialog", { name: "Stop COM-89?" });
    expect(dialogo).toHaveAttribute("aria-modal", "true");
    expect(dialogo).toHaveAccessibleDescription(expect.stringContaining("Pauses the run."));
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toHaveAttribute("data-variant", "danger");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("confirm fires onConfirm", async () => {
    const onConfirm = vi.fn();
    render(<Harness onConfirm={onConfirm} />);
    await abrir();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("escape and cancel close, overlay does not", async () => {
    const onCancel = vi.fn();
    render(<Harness onCancel={onCancel} />);
    await abrir();
    await userEvent.click(screen.getByTestId("dialog-overlay"));
    expect(onCancel).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(1);
    await abrir();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(2);
  });

  it("ignores an Escape already handled", async () => {
    const onCancel = vi.fn();
    render(<Harness onCancel={onCancel} />);
    await abrir();
    const tratador = (ev: KeyboardEvent) => ev.preventDefault();
    // Listener em body roda antes do de document, como o Select dentro do diálogo.
    document.body.addEventListener("keydown", tratador);
    await userEvent.keyboard("{Escape}");
    document.body.removeEventListener("keydown", tratador);
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("returns focus", async () => {
    render(<Harness />);
    await abrir();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
  });

  it("does not throw when the opener left the DOM", async () => {
    const { rerender } = render(<Harness />);
    await abrir();
    rerender(<></>);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("traps Tab and Shift+Tab", async () => {
    render(<Harness />);
    await abrir();
    screen.getByRole("button", { name: "Stop" }).focus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Stop" })).toHaveFocus();
  });

  it("busy põe o spinner no botão de confirmação", async () => {
    const { rerender } = render(<Harness />);
    await abrir();
    rerender(<Harness busy />);
    expect(screen.getByRole("button", { name: "Stop" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "Cancel" })).not.toHaveAttribute("aria-busy");
  });

  it("busy disables buttons, ignores Escape and keeps focus inside", async () => {
    const onCancel = vi.fn();
    const { rerender } = render(<Harness onCancel={onCancel} />);
    await abrir();
    rerender(<Harness onCancel={onCancel} busy />);
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop" })).toBeDisabled();
    const dialogo = screen.getByRole("dialog");
    expect(dialogo).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(onCancel).not.toHaveBeenCalled();
    await userEvent.tab();
    expect(dialogo).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(dialogo).toHaveFocus();
  });

  it("busy ending returns focus to Cancel", async () => {
    const { rerender } = render(<Harness />);
    await abrir();
    rerender(<Harness busy />);
    rerender(<Harness busy={false} />);
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("recovers Esc and Tab when focus is outside the dialog", async () => {
    const onCancel = vi.fn();
    render(<Harness onCancel={onCancel} />);
    await abrir();
    await userEvent.click(screen.getByTestId("dialog-overlay"));
    act(() => (document.activeElement as HTMLElement).blur());
    expect(document.body).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("dialog").contains(document.activeElement)).toBe(true);
    act(() => (document.activeElement as HTMLElement).blur());
    await userEvent.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("does not steal focus on rerender with new callbacks", async () => {
    const { rerender } = render(<Harness />);
    await abrir();
    screen.getByRole("button", { name: "Stop" }).focus();
    rerender(<Harness onCancel={() => {}} />);
    expect(screen.getByRole("button", { name: "Stop" })).toHaveFocus();
  });

  it("mono list", async () => {
    render(<Harness />);
    await abrir();
    expect(screen.getByText("CLAUDE.md")).toBeInTheDocument();
    expect(screen.getByText(".factory.toml")).toBeInTheDocument();
  });

  it("mouse focuses an input child and the bare overlay keeps focus", async () => {
    render(
      <ConfirmDialog open title="T" description="D" confirmLabel="Stop" tone="primary" onConfirm={() => {}} onCancel={() => {}}>
        <input aria-label="Reason" />
      </ConfirmDialog>,
    );
    await userEvent.click(screen.getByLabelText("Reason"));
    expect(screen.getByLabelText("Reason")).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Stop" })).toHaveFocus();
    screen.getByRole("button", { name: "Cancel" }).focus();
    await userEvent.click(screen.getByTestId("dialog-overlay"));
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("Shift+Tab from an element outside the focusable list does not throw", async () => {
    render(
      <ConfirmDialog open title="T" description="D" confirmLabel="Stop" tone="primary" onConfirm={() => {}} onCancel={() => {}}>
        <p tabIndex={-1}>Note</p>
      </ConfirmDialog>,
    );
    screen.getByText("Note").focus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Stop" })).toHaveFocus();
  });
});
