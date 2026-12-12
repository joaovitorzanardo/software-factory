import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button, ExternalLinkButton, type ButtonVariant } from "./Button";

describe("Button", () => {
  it.each<ButtonVariant>(["primary", "secondary", "danger", "ghost"])("renders variants: %s", (variant) => {
    render(<Button variant={variant}>Stop</Button>);
    expect(screen.getByRole("button", { name: "Stop" })).toHaveAttribute("data-variant", variant);
  });

  it("defaults to secondary medium button type", () => {
    render(<Button>Stop</Button>);
    const botao = screen.getByRole("button", { name: "Stop" });
    expect(botao).toHaveAttribute("data-variant", "secondary");
    expect(botao).toHaveAttribute("data-size", "medium");
    expect(botao).toHaveAttribute("type", "button");
  });

  it("small size", () => {
    render(<Button size="small">Stop</Button>);
    expect(screen.getByRole("button", { name: "Stop" })).toHaveAttribute("data-size", "small");
  });

  it("disabled does not fire", async () => {
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        Stop
      </Button>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onClick).not.toHaveBeenCalled();
  });

  it("busy desabilita, marca aria-busy e mostra o spinner", () => {
    const { rerender } = render(<Button busy>Stop</Button>);
    const botao = screen.getByRole("button", { name: "Stop" });
    expect(botao).toBeDisabled();
    expect(botao).toHaveAttribute("aria-busy", "true");
    expect(within(botao).getByTestId("button-spinner")).toBeInTheDocument();
    rerender(<Button>Stop</Button>);
    expect(screen.getByRole("button", { name: "Stop" })).not.toHaveAttribute("aria-busy");
    expect(screen.queryByTestId("button-spinner")).not.toBeInTheDocument();
  });

  it("external link", () => {
    render(<ExternalLinkButton href="https://linear.app/x">Open in Linear</ExternalLinkButton>);
    const link = screen.getByRole("link", { name: /Open in Linear\s+↗/ });
    expect(link).toHaveAttribute("href", "https://linear.app/x");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("external link without arrow", () => {
    render(
      <ExternalLinkButton href="https://x.test" arrow={false}>
        Read setup guide
      </ExternalLinkButton>,
    );
    expect(screen.getByRole("link").textContent).toBe("Read setup guide");
  });
  it("external link: variante secondary por padrão e primary quando pedida", () => {
    const { rerender } = render(<ExternalLinkButton href="https://x.test">Abrir</ExternalLinkButton>);
    expect(screen.getByRole("link")).toHaveAttribute("data-variant", "secondary");
    rerender(<ExternalLinkButton href="https://x.test" variant="primary">Abrir</ExternalLinkButton>);
    expect(screen.getByRole("link")).toHaveAttribute("data-variant", "primary");
  });

  it("external link: chama onClick e mantém target/rel", async () => {
    const onClick = vi.fn();
    render(<ExternalLinkButton href="https://x.test" onClick={onClick}>Abrir</ExternalLinkButton>);
    const link = screen.getByRole("link");
    link.addEventListener("click", (ev) => ev.preventDefault());
    await userEvent.click(link);
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });
});
