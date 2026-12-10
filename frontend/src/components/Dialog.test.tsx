import { useRef, useState } from "react";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Dialog } from "./Dialog";

type HarnessProps = { onClose?: () => void; dismissible?: boolean; width?: 480 | 560; comFooter?: boolean; focarCampo?: boolean };

function Harness({ onClose = () => {}, dismissible, width, comFooter = true, focarCampo = false }: HarnessProps) {
  const [aberto, setAberto] = useState(false);
  const [passo, setPasso] = useState(1);
  const [texto, setTexto] = useState("");
  const campo = useRef<HTMLInputElement>(null);
  return (
    <>
      <button onClick={() => setAberto(true)}>Open</button>
      <Dialog
        open={aberto}
        // Inline de propósito: muda a cada render.
        onClose={() => {
          onClose();
          setAberto(false);
        }}
        dismissible={dismissible}
        width={width}
        labelledBy="t"
        describedBy="d"
        initialFocus={focarCampo ? campo : undefined}
        footer={comFooter ? <button>Connect</button> : undefined}
      >
        <h2 id="t">Sign in</h2>
        <p id="d">Use your account.</p>
        <input ref={campo} aria-label="Code" value={texto} onChange={(e) => setTexto(e.target.value)} />
        {passo === 1 && <button onClick={() => setPasso(2)}>Next</button>}
      </Dialog>
    </>
  );
}

const abrir = () => userEvent.click(screen.getByRole("button", { name: "Open" }));

describe("Dialog", () => {
  it("closed renders nothing", () => {
    render(<Harness />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renders free content and footer in a portal", async () => {
    const { container } = render(<Harness />);
    await abrir();
    const dialogo = screen.getByRole("dialog", { name: "Sign in" });
    expect(dialogo).toHaveAttribute("aria-modal", "true");
    expect(dialogo).toHaveAccessibleDescription("Use your account.");
    expect(dialogo).toContainElement(screen.getByRole("button", { name: "Connect" }));
    expect(container).not.toContainElement(dialogo);
  });

  it("works without footer", async () => {
    render(<Harness comFooter={false} />);
    await abrir();
    expect(screen.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("dialog-footer")).not.toBeInTheDocument();
  });

  it.each([[undefined, "480"], [560, "560"]] as const)("width %s", async (width, esperado) => {
    render(<Harness width={width} />);
    await abrir();
    expect(screen.getByRole("dialog")).toHaveAttribute("data-width", esperado);
  });

  it("focuses the panel by default and initialFocus when given", async () => {
    const { unmount } = render(<Harness />);
    await abrir();
    expect(screen.getByRole("dialog")).toHaveFocus();
    unmount();
    render(<Harness focarCampo />);
    await abrir();
    expect(screen.getByLabelText("Code")).toHaveFocus();
  });

  it("traps Tab and Shift+Tab across content and footer", async () => {
    render(<Harness />);
    await abrir();
    screen.getByRole("button", { name: "Connect" }).focus();
    await userEvent.tab();
    expect(screen.getByLabelText("Code")).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Connect" })).toHaveFocus();
  });

  it("Escape closes and returns focus to the opener; overlay click does not close", async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    await abrir();
    await userEvent.click(screen.getByTestId("dialog-overlay"));
    expect(onClose).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
  });

  it("not dismissible ignores Escape", async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} dismissible={false} />);
    await abrir();
    await userEvent.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("typing keeps focus in the field", async () => {
    render(<Harness />);
    await abrir();
    await userEvent.type(screen.getByLabelText("Code"), "abc-123");
    expect(screen.getByLabelText("Code")).toHaveValue("abc-123");
    expect(screen.getByLabelText("Code")).toHaveFocus();
  });

  it("recovers focus and Escape when the focused button goes away", async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    await abrir();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(document.body).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement);
    act(() => (document.activeElement as HTMLElement).blur());
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
