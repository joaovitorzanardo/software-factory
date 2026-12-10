import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PeriodPicker } from "./PeriodPicker";
import type { PeriodValue, PresetPeriod } from "./useFilterParams";

const PRESETS: PresetPeriod[] = ["today", "week", "14d"];
const RANGE: PeriodValue = { period: "range", from: "2026-12-01", to: "2026-12-07" };

function abrir(value: PeriodValue = { period: "14d" }) {
  const onChange = vi.fn();
  render(
    <>
      <PeriodPicker value={value} onChange={onChange} presets={PRESETS} />
      <p>fora</p>
    </>,
  );
  return onChange;
}

const botao = (name: string | RegExp) => screen.getByRole("button", { name });
const dialogo = () => screen.getByRole("dialog", { name: "Custom range" });
const dia = (n: number) => within(dialogo()).getByRole("button", { name: new RegExp(`December ${n}(st|nd|rd|th), 2026`) });
const apply = () => within(dialogo()).getByRole("button", { name: "Apply" });

describe("PeriodPicker", () => {
  beforeEach(() => {
    // Só o Date é falso: os timers reais continuam servindo ao userEvent.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 10, 12));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("presets", async () => {
    const onChange = abrir();
    expect(botao("Today")).toHaveAttribute("aria-pressed", "false");
    expect(botao("This week")).toHaveAttribute("aria-pressed", "false");
    expect(botao("Last 14 days")).toHaveAttribute("aria-pressed", "true");
    expect(botao("Custom")).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByRole("button", { name: "Last 30 days" })).not.toBeInTheDocument();
    await userEvent.click(botao("Today"));
    expect(onChange).toHaveBeenCalledExactlyOnceWith({ period: "today" });
  });

  it("custom opens calendar", async () => {
    const onChange = abrir();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(botao("Custom"));
    expect(apply()).toBeDisabled();
    await userEvent.click(dia(2));
    expect(apply()).toBeDisabled();
    await userEvent.click(dia(8));
    await userEvent.click(apply());
    expect(onChange).toHaveBeenCalledExactlyOnceWith({ period: "range", from: "2026-12-02", to: "2026-12-08" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(botao("Custom")).toHaveFocus();
  });

  it("days in reverse order and single day", async () => {
    const onChange = abrir();
    await userEvent.click(botao("Custom"));
    await userEvent.click(dia(8));
    await userEvent.click(dia(2));
    await userEvent.click(apply());
    expect(onChange).toHaveBeenLastCalledWith({ period: "range", from: "2026-12-02", to: "2026-12-08" });
    await userEvent.click(botao("Custom"));
    await userEvent.click(dia(5));
    await userEvent.click(dia(5));
    await userEvent.click(apply());
    expect(onChange).toHaveBeenLastCalledWith({ period: "range", from: "2026-12-05", to: "2026-12-05" });
  });

  it.each(["no botão", "num dia", "no corpo do popover"])("Esc closes without change: foco %s", async (onde) => {
    const onChange = abrir();
    await userEvent.click(botao("Custom"));
    if (onde === "no botão") botao("Custom").focus();
    if (onde === "num dia") await userEvent.click(dia(2));
    if (onde === "no corpo do popover") await userEvent.click(dialogo());
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(botao("Custom")).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("cancel closes without change and draft resets", async () => {
    const onChange = abrir();
    await userEvent.click(botao("Custom"));
    await userEvent.click(dia(2));
    await userEvent.click(dia(8));
    await userEvent.click(within(dialogo()).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(botao("Custom")).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
    await userEvent.click(botao("Custom"));
    expect(apply()).toBeDisabled();
  });

  it("click outside closes", async () => {
    abrir();
    await userEvent.click(botao("Custom"));
    await userEvent.click(screen.getByText("fora"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("click outside does not force focus to Custom", async () => {
    abrir();
    await userEvent.click(botao("Custom"));
    const focar = vi.spyOn(botao("Custom"), "focus");
    await userEvent.click(screen.getByText("fora"));
    expect(focar).not.toHaveBeenCalled();
  });

  it("custom selected label", async () => {
    abrir(RANGE);
    const custom = botao("Dec 1 – Dec 7");
    expect(custom).toHaveAttribute("aria-pressed", "true");
    expect(botao("Last 14 days")).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(custom);
    // O rascunho começa no intervalo atual.
    expect(dia(1)).toHaveAccessibleName(/selected/);
    expect(dia(7)).toHaveAccessibleName(/selected/);
    expect(dia(8)).not.toHaveAccessibleName(/selected/);
    expect(apply()).toBeEnabled();
    // Com o intervalo completo, o próximo clique começa outro.
    await userEvent.click(dia(3));
    expect(apply()).toBeDisabled();
  });

  it("no future days", async () => {
    abrir();
    await userEvent.click(botao("Custom"));
    expect(dia(10)).toBeEnabled();
    expect(dia(11)).toBeDisabled();
    expect(dia(31)).toBeDisabled();
  });
});
