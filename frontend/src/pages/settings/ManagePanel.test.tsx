import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { provider } from "./fixtures";
import { ManagePanel } from "./ManagePanel";
import type { SaveKeyError } from "./useProviders";

function setup(partial: Partial<React.ComponentProps<typeof ManagePanel>> = {}) {
  const props = {
    provider: provider("claude"),
    testing: false,
    editingKey: false,
    onEditKey: vi.fn(),
    onTest: vi.fn(),
    onSaveKey: vi.fn<(v: string) => Promise<SaveKeyError | null>>().mockResolvedValue(null),
    onSignIn: vi.fn(),
    onDisconnect: vi.fn(),
    ...partial,
  };
  render(<ManagePanel {...props} />);
  return props;
}
const apiKey = (o = {}) => provider("claude", { auth_method: "api_key", mask: "••••a9F3", account_display: null, plan_label: null, ...o });

describe("ManagePanel", () => {
  it("account method", () => {
    setup();
    expect(screen.getByRole("combobox", { name: /Authentication method/ })).toHaveTextContent("Account (subscription)");
    expect(screen.getByText("Signed in as j•••@gmail.com · Max plan")).toBeInTheDocument();
    expect(screen.getByText("Uses your subscription. Credential actions apply immediately.")).toBeInTheDocument();
    for (const n of ["Test connection", "Reconnect", "Disconnect"]) expect(screen.getByRole("button", { name: n })).toBeEnabled();
  });

  it("account without a display name", () => {
    setup({ provider: provider("claude", { account_display: null }) });
    expect(screen.getByText("Account connected")).toBeInTheDocument();
  });

  it("reconnect calls onSignIn and is disabled without it", async () => {
    const p = setup();
    await userEvent.click(screen.getByRole("button", { name: "Reconnect" }));
    expect(p.onSignIn).toHaveBeenCalledTimes(1);
  });

  it("reconnect is disabled without onSignIn", () => {
    setup({ onSignIn: undefined });
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeDisabled();
  });

  it("api key method shows the mask", () => {
    setup({ provider: apiKey() });
    expect(screen.getByText("••••a9F3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replace key" })).toBeInTheDocument();
    expect(screen.getByText("Your key is stored securely. Credential updates apply immediately.")).toBeInTheDocument();
  });

  it("replace key opens the editor without a dialog", async () => {
    const p = setup({ provider: apiKey() });
    await userEvent.click(screen.getByRole("button", { name: "Replace key" }));
    expect(p.onEditKey).toHaveBeenCalledWith(true);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("switching to API key asks first", async () => {
    const p = setup();
    await userEvent.click(screen.getByRole("combobox", { name: /Authentication method/ }));
    await userEvent.click(screen.getByRole("option", { name: "API key" }));
    const dialog = screen.getByRole("dialog", { name: "Switch to API key?" });
    expect(within(dialog).getByText("This signs out j•••@gmail.com. Tasks will use your API key and be billed per token.")).toBeInTheDocument();
    expect(p.onEditKey).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Switch to API key" }));
    expect(p.onEditKey).toHaveBeenCalledWith(true);
  });

  it("switching without a display name", async () => {
    setup({ provider: provider("claude", { account_display: null }) });
    await userEvent.click(screen.getByRole("combobox", { name: /Authentication method/ }));
    await userEvent.click(screen.getByRole("option", { name: "API key" }));
    expect(screen.getByText("This signs out your account. Tasks will use your API key and be billed per token.")).toBeInTheDocument();
  });

  it("cancel keeps the method", async () => {
    const p = setup();
    await userEvent.click(screen.getByRole("combobox", { name: /Authentication method/ }));
    await userEvent.click(screen.getByRole("option", { name: "API key" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("combobox", { name: /Authentication method/ })).toHaveTextContent("Account (subscription)");
    expect(p.onEditKey).not.toHaveBeenCalled();
  });

  it("choosing Account from API key calls onSignIn", async () => {
    const p = setup({ provider: apiKey() });
    await userEvent.click(screen.getByRole("combobox", { name: /Authentication method/ }));
    await userEvent.click(screen.getByRole("option", { name: "Account (subscription)" }));
    expect(p.onSignIn).toHaveBeenCalledTimes(1);
  });

  it("account option is disabled without onSignIn", async () => {
    const p = setup({ provider: apiKey(), onSignIn: undefined });
    await userEvent.click(screen.getByRole("combobox", { name: /Authentication method/ }));
    const opcao = screen.getByRole("option", { name: "Account (subscription)" });
    expect(opcao).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(opcao);
    expect(p.onSignIn).toBeUndefined();
  });

  it("saves the key", async () => {
    const p = setup({ editingKey: true });
    expect(screen.getByRole("combobox", { name: /Authentication method/ })).toHaveTextContent("API key");
    const save = screen.getByRole("button", { name: "Save key" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByPlaceholderText("Paste your API key"), "sk-test-123456789");
    await userEvent.click(save);
    expect(p.onSaveKey).toHaveBeenCalledWith("sk-test-123456789");
  });

  it("uses a password input", () => {
    setup({ editingKey: true });
    const input = screen.getByPlaceholderText("Paste your API key");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "off");
    expect(input).toHaveAttribute("placeholder", "Paste your API key");
  });

  it("cancel closes the editor", async () => {
    const p = setup({ editingKey: true });
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(p.onEditKey).toHaveBeenCalledWith(false);
  });

  it("clears the field after saving", async () => {
    const p = setup({ editingKey: true });
    await userEvent.type(screen.getByPlaceholderText("Paste your API key"), "sk-test-123456789");
    await userEvent.click(screen.getByRole("button", { name: "Save key" }));
    expect(p.onEditKey).toHaveBeenCalledWith(false);
    expect(screen.getByPlaceholderText("Paste your API key")).toHaveValue("");
    expect(document.body.textContent).not.toContain("sk-test-123456789");
  });

  it.each([
    ["invalid", "Enter a valid API key."],
    ["env_managed", "This credential is managed by the environment."],
    ["no_master_key", "The server can't store credentials: FACTORY_CREDENTIALS_KEY isn't set."],
    ["failed", "Couldn't save the key. Try again."],
  ] as const)("save error %s", async (codigo, texto) => {
    const p = setup({ editingKey: true, onSaveKey: vi.fn().mockResolvedValue(codigo) });
    await userEvent.type(screen.getByPlaceholderText("Paste your API key"), "sk-bad");
    await userEvent.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    expect(p.onEditKey).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText("Paste your API key")).toHaveValue("sk-bad");
  });

  it("testing disables the key field", () => {
    setup({ editingKey: true, testing: true });
    expect(screen.getByPlaceholderText("Paste your API key")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save key" })).toBeDisabled();
  });

  it("choosing Account while switching from an account closes the editor", async () => {
    const p = setup({ editingKey: true });
    await userEvent.click(screen.getByRole("combobox", { name: /Authentication method/ }));
    await userEvent.click(screen.getByRole("option", { name: "Account (subscription)" }));
    expect(p.onEditKey).toHaveBeenCalledWith(false);
    expect(p.onSignIn).not.toHaveBeenCalled();
  });

  it("Enter in the field saves the key", async () => {
    const p = setup({ editingKey: true });
    await userEvent.type(screen.getByPlaceholderText("Paste your API key"), "sk-test-123456789{Enter}");
    expect(p.onSaveKey).toHaveBeenCalledWith("sk-test-123456789");
  });

  it("Enter with an empty field does not save", async () => {
    const p = setup({ editingKey: true });
    await userEvent.type(screen.getByPlaceholderText("Paste your API key"), "{Enter}");
    expect(p.onSaveKey).not.toHaveBeenCalled();
  });

  it("Enter while testing does not save", async () => {
    const p = setup({ editingKey: true, testing: true });
    fireEvent.submit(screen.getByPlaceholderText("Paste your API key").closest("form")!);
    expect(p.onSaveKey).not.toHaveBeenCalled();
  });

  it("Cancel does not submit the form", async () => {
    const p = setup({ editingKey: true });
    await userEvent.type(screen.getByPlaceholderText("Paste your API key"), "sk-x");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(p.onSaveKey).not.toHaveBeenCalled();
  });

  it("links the save error to the field", async () => {
    setup({ editingKey: true, onSaveKey: vi.fn().mockResolvedValue("invalid") });
    const input = screen.getByPlaceholderText("Paste your API key");
    await userEvent.type(input, "bad");
    await userEvent.click(screen.getByRole("button", { name: "Save key" }));
    const erro = await screen.findByRole("alert");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.getAttribute("aria-describedby")).toBe(erro.id);
    expect(erro.id).not.toBe("");
  });

  it("testing disables everything", () => {
    setup({ testing: true });
    expect(screen.getByRole("button", { name: "Testing…" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: /Authentication method/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeDisabled();
  });

  it("env credential is read only", async () => {
    const p = setup({
      provider: provider("claude", { managed_by_env: true, env_var: "CLAUDE_CODE_OAUTH_TOKEN", credential_source: "env", mask: "••••9z" }),
    });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByText("Account (subscription) · Environment")).toBeInTheDocument();
    expect(screen.getByText("Read only")).toBeInTheDocument();
    expect(screen.getByText("Set by environment variable CLAUDE_CODE_OAUTH_TOKEN. Remove it from .env to manage it here.")).toBeInTheDocument();
    expect(screen.getByText("Reconnect and disconnect are unavailable while this credential is managed by the environment.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(p.onTest).toHaveBeenCalled();
  });

  it("env credential without a variable name", () => {
    setup({ provider: provider("claude", { managed_by_env: true, env_var: null }) });
    expect(screen.getByText("Set by an environment variable. Remove it from .env to manage it here.")).toBeInTheDocument();
  });

  it("disconnect calls onDisconnect", async () => {
    const p = setup();
    await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(p.onDisconnect).toHaveBeenCalledTimes(1);
  });
});
