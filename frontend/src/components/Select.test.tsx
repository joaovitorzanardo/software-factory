import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Select } from "./Select";

const opcoes = [
  { value: "running", label: "Running" },
  { value: "failed", label: "Failed" },
];

function montar(value: string | null = null) {
  const onChange = vi.fn();
  render(<Select label="Status" allLabel="All statuses" options={opcoes} value={value} onChange={onChange} />);
  return { onChange, caixa: screen.getByRole("combobox") };
}

describe("Select", () => {
  it("closed", () => {
    const { caixa } = montar();
    expect(caixa).toHaveAccessibleName("Status All statuses");
    expect(caixa).toHaveAttribute("aria-haspopup", "listbox");
    expect(caixa).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("opens and picks by click", async () => {
    const user = userEvent.setup();
    const { caixa, onChange } = montar();
    await user.click(caixa);
    expect(caixa).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    expect(screen.getAllByRole("option")).toHaveLength(3);
    await user.click(screen.getByRole("option", { name: "Failed" }));
    expect(onChange).toHaveBeenCalledWith("failed");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(caixa).toHaveFocus();
  });

  it("selected option", async () => {
    const user = userEvent.setup();
    const { caixa } = montar("failed");
    expect(caixa).toHaveTextContent("Failed");
    expect(caixa).toHaveAccessibleName("Status Failed");
    await user.click(caixa);
    expect(screen.getByRole("option", { name: "Failed" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("option", { name: "All statuses" })).toHaveAttribute("aria-selected", "false");
  });

  it("unknown value shows the raw value with nothing selected", async () => {
    const user = userEvent.setup();
    const { caixa } = montar("stale");
    expect(caixa).toHaveTextContent("stale");
    await user.click(caixa);
    for (const o of screen.getAllByRole("option")) expect(o).toHaveAttribute("aria-selected", "false");
  });

  it("keyboard", async () => {
    const user = userEvent.setup();
    const { caixa, onChange } = montar("failed");
    caixa.focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    const ativo = () => document.getElementById(caixa.getAttribute("aria-activedescendant") ?? "");
    expect(ativo()).toHaveTextContent("Failed");
    await user.keyboard("{ArrowUp}");
    expect(ativo()).toHaveTextContent("Running");
    await user.keyboard("{End}");
    expect(ativo()).toHaveTextContent("Failed");
    await user.keyboard("{Home}");
    expect(ativo()).toHaveTextContent("All statuses");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(onChange).toHaveBeenCalledWith("running");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(caixa).toHaveFocus();
  });

  it("Enter and Space open when closed", async () => {
    const user = userEvent.setup();
    const { caixa } = montar();
    caixa.focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.keyboard(" ");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
  });

  it("Esc closes without onChange and returns focus", async () => {
    const user = userEvent.setup();
    const { caixa, onChange } = montar();
    await user.click(caixa);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
    expect(caixa).toHaveFocus();
  });

  it("all clears", async () => {
    const user = userEvent.setup();
    const { caixa, onChange } = montar("failed");
    await user.click(caixa);
    await user.click(screen.getByRole("option", { name: "All statuses" }));
    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("outside click closes without stealing focus", async () => {
    const user = userEvent.setup();
    const { caixa } = montar();
    await user.click(caixa);
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(caixa).toHaveFocus();
  });

  it("tabbing away closes the list", async () => {
    const user = userEvent.setup();
    render(
      <>
        <Select label="Status" allLabel="All statuses" options={opcoes} value={null} onChange={() => {}} />
        <button type="button">depois</button>
      </>,
    );
    await user.click(screen.getByRole("combobox"));
    await user.tab();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "depois" })).toHaveFocus();
  });

  it("keeps a valid active option when options shrink while open", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const { rerender } = render(
      <Select label="Status" allLabel="All statuses" options={opcoes} value={null} onChange={onChange} />,
    );
    const caixa = screen.getByRole("combobox");
    caixa.focus();
    await user.keyboard("{ArrowDown}{End}");
    rerender(<Select label="Status" allLabel="All statuses" options={[opcoes[0]]} value={null} onChange={onChange} />);
    expect(document.getElementById(caixa.getAttribute("aria-activedescendant") ?? "")).toBeInTheDocument();
    await user.keyboard("{Enter}");
    expect(onChange).toHaveBeenCalledWith(null);
  });
  describe("variante field", () => {
    const metodos = [
      { value: "api_key", label: "API key" },
      { value: "oauth", label: "OAuth", disabled: true },
      { value: "token", label: "Token" },
    ];

    function montarCampo(value: string | null = "api_key") {
      const onChange = vi.fn();
      render(
        <Select variant="field" label="Authentication method" options={metodos} value={value} onChange={onChange} />,
      );
      return { onChange, caixa: screen.getByRole("combobox", { name: /Authentication method/ }) };
    }

    it("field variant: label above, no all option", async () => {
      const user = userEvent.setup();
      const { caixa } = montarCampo();
      expect(screen.getByText("Authentication method")).toBeInTheDocument();
      await user.click(caixa);
      expect(screen.getAllByRole("option")).toHaveLength(3);
      expect(screen.queryByRole("option", { name: /All/ })).not.toBeInTheDocument();
    });

    it("field variant marks the chosen option", async () => {
      const user = userEvent.setup();
      const { caixa } = montarCampo();
      await user.click(caixa);
      expect(screen.getByRole("option", { name: "API key" })).toHaveAttribute("aria-selected", "true");
      expect(screen.getByRole("option", { name: "Token" })).toHaveAttribute("aria-selected", "false");
    });

    it("disabled select does not open", async () => {
      const user = userEvent.setup();
      render(<Select variant="field" disabled label="Method" options={metodos} value="api_key" onChange={() => {}} />);
      const caixa = screen.getByRole("combobox");
      expect(caixa).toBeDisabled();
      await user.click(caixa);
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    });

    it("skips and ignores a disabled option", async () => {
      const user = userEvent.setup();
      const { caixa, onChange } = montarCampo();
      caixa.focus();
      await user.keyboard("{ArrowDown}");
      const ativo = () => document.getElementById(caixa.getAttribute("aria-activedescendant") ?? "");
      expect(ativo()).toHaveTextContent("API key");
      await user.keyboard("{ArrowDown}");
      expect(ativo()).toHaveTextContent("Token");
      await user.keyboard("{ArrowUp}");
      expect(ativo()).toHaveTextContent("API key");
      const oauth = screen.getByRole("option", { name: "OAuth" });
      expect(oauth).toHaveAttribute("aria-disabled", "true");
      await user.click(oauth);
      expect(onChange).not.toHaveBeenCalled();
      expect(screen.getByRole("listbox")).toBeInTheDocument();
    });
  });
});
