import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FailoverConnector } from "./FailoverConnector";
import { providersResponse } from "./fixtures";

const CONECTOR = providersResponse().connector;

function renderConector(partial: Partial<Parameters<typeof FailoverConnector>[0]> = {}) {
  const onSwap = vi.fn();
  const onToggle = vi.fn();
  render(<FailoverConnector connector={CONECTOR} failover busy={false} onSwap={onSwap} onToggle={onToggle} {...partial} />);
  return { onSwap, onToggle };
}

const chave = () => screen.getByRole("switch", { name: "Automatic failover" });
const trocar = () => screen.getByRole("button", { name: "Swap order" });

describe("FailoverConnector", () => {
  it("shows the connector", () => {
    renderConector();
    expect(screen.getByText(CONECTOR.title)).toBeInTheDocument();
    expect(screen.getByText(CONECTOR.detail)).toBeInTheDocument();
    expect(chave()).toHaveAttribute("aria-checked", "true");
    expect(chave()).toBeEnabled();
    expect(screen.getByText("On")).toBeInTheDocument();
  });

  it("acts", async () => {
    const user = userEvent.setup();
    const { onSwap, onToggle } = renderConector();
    await user.click(trocar());
    expect(onSwap).toHaveBeenCalledTimes(1);
    await user.click(chave());
    expect(onToggle.mock.calls).toEqual([[false]]);
    chave().focus();
    await user.keyboard(" ");
    expect(onToggle.mock.calls).toEqual([[false], [false]]);
  });

  it("turns on", async () => {
    const { onToggle } = renderConector({ failover: false });
    await userEvent.click(chave());
    expect(onToggle.mock.calls).toEqual([[true]]);
  });

  it("unavailable", async () => {
    const { onToggle } = renderConector({ connector: { ...CONECTOR, can_toggle: false }, failover: false });
    expect(chave()).toBeDisabled();
    expect(chave()).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(trocar()).toBeEnabled();
    await userEvent.click(chave());
    expect(onToggle).not.toHaveBeenCalled();
  });

  it("turning off is never blocked", async () => {
    const { onToggle } = renderConector({ connector: { ...CONECTOR, can_toggle: false }, failover: true });
    expect(chave()).toBeEnabled();
    expect(chave()).toHaveAttribute("aria-checked", "true");
    await userEvent.click(chave());
    expect(onToggle.mock.calls).toEqual([[false]]);
  });

  it("busy looks disabled, keeps focus and ignores clicks", async () => {
    const { onSwap, onToggle } = renderConector({ busy: true });
    for (const controle of [chave(), trocar()]) {
      expect(controle).toHaveAttribute("aria-disabled", "true");
      expect(controle).toBeEnabled();
      await userEvent.click(controle);
    }
    expect(onSwap).not.toHaveBeenCalled();
    expect(onToggle).not.toHaveBeenCalled();
  });
});
