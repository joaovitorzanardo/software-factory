import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { provider } from "./fixtures";
import { ProviderCard } from "./ProviderCard";

const now = new Date("2026-12-11T12:00:00Z");
const renderCard = (p = provider("claude"), onDisconnect = vi.fn()) => {
  render(<ProviderCard provider={p} now={now} onDisconnect={onDisconnect} />);
  return onDisconnect;
};

describe("ProviderCard", () => {
  it("connected card", () => {
    renderCard();
    expect(screen.getByRole("heading", { level: 3, name: "Claude Code" })).toBeInTheDocument();
    expect(screen.getByText("Primary")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Claude Code 5-hour usage" })).toHaveAttribute("aria-valuenow", "62");
    expect(screen.queryByRole("button", { name: "Sign in with Claude" })).not.toBeInTheDocument();
  });

  it("no badge without a role", () => {
    renderCard(provider("claude", { role: null }));
    expect(screen.queryByText("Primary")).not.toBeInTheDocument();
    expect(screen.queryByText("Fallback")).not.toBeInTheDocument();
  });

  it.each([
    ["claude", "Claude Code", "Sign in with Claude"],
    ["codex", "Codex", "Sign in with ChatGPT"],
  ] as const)("not connected (%s)", (id, label, botao) => {
    renderCard(provider(id, { status: "disconnected", role: null, auth_method: null, account_display: null, window: null, last_test: null }));
    expect(screen.getByText("Not connected")).toBeInTheDocument();
    expect(screen.getByText(`Connect your account to use ${label} for tasks.`)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: botao })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Manage/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });

  it("unreadable credential", () => {
    renderCard(provider("claude", { status: "disconnected", error: "FACTORY segredo vazado do back", window: null }));
    expect(screen.getByText("The saved credential can't be read. Check FACTORY_CREDENTIALS_KEY on the server.")).toBeInTheDocument();
    expect(screen.queryByText(/segredo vazado/)).not.toBeInTheDocument();
  });

  it.each([
    ["expired", "Sign-in expired"],
    ["test_failed", "Error"],
  ] as const)("%s", (status, texto) => {
    renderCard(provider("claude", { status }));
    expect(screen.getAllByText(texto).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Manage/ })).toBeInTheDocument();
  });

  it("manage toggles the panel", async () => {
    const p = provider("claude");
    const onDisconnect = renderCard(p);
    const manage = screen.getByRole("button", { name: /Manage/ });
    expect(manage).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(manage);
    expect(manage).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(onDisconnect).toHaveBeenCalledWith(p);
    await userEvent.click(manage);
    expect(screen.queryByRole("button", { name: "Disconnect" })).not.toBeInTheDocument();
  });

  it("env credential", async () => {
    renderCard(provider("claude", { managed_by_env: true, env_var: "CLAUDE_CODE_OAUTH_TOKEN" }));
    await userEvent.click(screen.getByRole("button", { name: /Manage/ }));
    expect(screen.getByText("Set by environment variable CLAUDE_CODE_OAUTH_TOKEN. Remove it from .env to manage it here.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeDisabled();
  });

  it("no meter without a window", () => {
    renderCard(provider("claude", { window: null }));
    expect(screen.getByText("Usage unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });

  describe("sign-in", () => {
    const desconectado = (id: "claude" | "codex") =>
      provider(id, { status: "disconnected", role: null, auth_method: null, account_display: null, window: null, last_test: null });

    it("codex calls onSignIn", async () => {
      const onSignIn = vi.fn();
      const p = desconectado("codex");
      render(<ProviderCard provider={p} now={now} onDisconnect={vi.fn()} onSignIn={onSignIn} />);
      const botao = screen.getByRole("button", { name: "Sign in with ChatGPT" });
      expect(botao).toBeEnabled();
      await userEvent.click(botao);
      expect(onSignIn).toHaveBeenCalledWith(p);
    });

    it("codex without onSignIn stays disabled", () => {
      renderCard(desconectado("codex"));
      expect(screen.getByRole("button", { name: "Sign in with ChatGPT" })).toBeDisabled();
    });

    it("claude stays disabled even with onSignIn", () => {
      render(<ProviderCard provider={desconectado("claude")} now={now} onDisconnect={vi.fn()} onSignIn={vi.fn()} />);
      expect(screen.getByRole("button", { name: "Sign in with Claude" })).toBeDisabled();
    });
  });
});
