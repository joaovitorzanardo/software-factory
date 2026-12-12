import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SignInDialog } from "./SignInDialog";
import { SignInStep } from "./SignInStep";

function montar(props: { onClose?: () => void; onEscape?: () => void } = {}) {
  return render(
    <SignInDialog logo="/codex.svg" title="Sign in to Codex" description="Follow the steps." onEscape={props.onEscape ?? (() => {})} onClose={props.onClose} footer={<button>Done</button>}>
      <p>Conteúdo</p>
    </SignInDialog>,
  );
}

describe("SignInDialog", () => {
  it("tem nome acessível igual ao título", () => {
    montar();
    expect(screen.getByRole("dialog", { name: "Sign in to Codex" })).toHaveAccessibleDescription("Follow the steps.");
    expect(screen.getByText("Conteúdo")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Done" })).toBeInTheDocument();
  });

  it("o × chama onClose", async () => {
    const onClose = vi.fn();
    montar({ onClose });
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("sem onClose não há botão Close", () => {
    montar();
    expect(screen.queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
  });

  it("Esc chama onEscape", async () => {
    const onEscape = vi.fn();
    montar({ onEscape });
    await userEvent.keyboard("{Escape}");
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it("o logo é decorativo", () => {
    montar();
    expect(screen.getByRole("dialog").querySelector("img")).toHaveAttribute("alt", "");
  });
});

describe("SignInStep", () => {
  it("mostra o número quando não concluído", () => {
    render(<SignInStep number={2} done={false} title="Enter the code">x</SignInStep>);
    expect(screen.getByText("2")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByText("(done)")).not.toBeInTheDocument();
    expect(screen.getByText("x")).toBeInTheDocument();
  });

  it("mostra ✓ e (done) só para leitor de tela quando concluído", () => {
    render(<SignInStep number={1} done title="Open the page">x</SignInStep>);
    expect(screen.getByText("✓")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByText("1")).not.toBeInTheDocument();
    expect(screen.getByText("(done)")).toBeInTheDocument();
  });
});

describe("SignInStep", () => {
  it("SignInStep highlight paints the circle", () => {
    const { container, rerender } = render(
      <SignInStep number={1} done={false} title="Passo" highlight>
        <p>x</p>
      </SignInStep>,
    );
    expect(container.querySelector("[data-highlight]")).toHaveAttribute("data-highlight", "true");
    rerender(
      <SignInStep number={1} done={false} title="Passo">
        <p>x</p>
      </SignInStep>,
    );
    expect(container.querySelector("[data-highlight]")).toBeNull();
  });

  it("mostra a ação ao lado do título", () => {
    render(
      <SignInStep number={1} done title="Passo" action={<button>Edit</button>}>
        <p>x</p>
      </SignInStep>,
    );
    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });
});
