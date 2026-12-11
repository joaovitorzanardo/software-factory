import type { ComponentProps } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { provider } from "./fixtures";
import { ProviderCard } from "./ProviderCard";

const now = new Date("2026-12-11T12:00:00Z");
const renderCard = (p = provider("claude"), extra: Partial<ComponentProps<typeof ProviderCard>> = {}) => {
  const onDisconnect = vi.fn();
  const onTest = vi.fn();
  render(<ProviderCard provider={p} now={now} testing={false} onTest={onTest} onSaveKey={async () => null} onDisconnect={onDisconnect} {...extra} />);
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
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("no meter without a window", () => {
    renderCard(provider("claude", { window: null }));
    expect(screen.getByText("Usage unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });

  it("expired shows the alert with the panel closed", () => {
    renderCard(provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z" }));
    expect(screen.getByText("Sign-in expired", { selector: "[class*=status]" })).toBeInTheDocument();
    expect(screen.getByText("Your Claude sign-in expired on Nov 28, 2026 at 14:28. Sign in again.")).toBeInTheDocument();
    expect(screen.getByText("Usage unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disconnect" })).not.toBeInTheDocument();
  });

  it("Sign in again calls onSignIn", async () => {
    const onSignIn = vi.fn();
    const p = provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z" });
    renderCard(p, { onSignIn });
    await userEvent.click(screen.getByRole("button", { name: "Sign in again" }));
    expect(onSignIn).toHaveBeenCalledWith(p);
  });

  it("login button follows onSignIn", async () => {
    const off = provider("claude", { status: "disconnected", role: null, auth_method: null, window: null, last_test: null });
    const { unmount } = render(<ProviderCard provider={off} now={now} testing={false} onTest={vi.fn()} onSaveKey={async () => null} onDisconnect={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Sign in with Claude" })).toBeDisabled();
    unmount();
    const onSignIn = vi.fn();
    renderCard(off, { onSignIn });
    await userEvent.click(screen.getByRole("button", { name: "Sign in with Claude" }));
    expect(onSignIn).toHaveBeenCalledWith(off);
  });

  it("testing replaces the last line and disables Manage", () => {
    renderCard(provider("claude"), { testing: true });
    expect(screen.getByText("Testing connection…")).toBeInTheDocument();
    expect(screen.queryByText(/^Tested /)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Manage/ })).toBeDisabled();
  });

  it("Retry calls onTest", async () => {
    const onTest = vi.fn();
    const p = provider("claude", { status: "test_failed", status_reason: "test_failed", last_test: { tested_at: "2026-12-11T11:58:00Z", ok: false, error_code: "network", http_status: null } });
    renderCard(p, { onTest });
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onTest).toHaveBeenCalledWith(p);
  });

  it("Replace key opens the panel in edit mode", async () => {
    const p = provider("claude", {
      status: "expired", status_reason: "test_rejected", auth_method: "api_key", mask: "••••a9F3",
      last_test: { tested_at: "2026-12-11T11:58:00Z", ok: false, error_code: "rejected", http_status: 401 },
    });
    renderCard(p);
    await userEvent.click(screen.getByRole("button", { name: "Replace key" }));
    expect(screen.getByRole("button", { name: /Manage/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByPlaceholderText("Paste your API key")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save key" })).toBeInTheDocument();
  });

  it("env credential rejected offers only Retry", () => {
    const p = provider("claude", {
      status: "expired", status_reason: "test_rejected", auth_method: "api_key", mask: "••••a9F3", managed_by_env: true, env_var: "ANTHROPIC_API_KEY",
      last_test: { tested_at: "2026-12-11T11:58:00Z", ok: false, error_code: "rejected", http_status: 401 },
    });
    renderCard(p, { onSignIn: vi.fn() });
    expect(screen.getByText(/Update ANTHROPIC_API_KEY in \.env to reconnect/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replace key" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in again" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("collapsing the panel discards the key editor", async () => {
    const p = provider("claude", { auth_method: "api_key", mask: "••••a9F3", account_display: null, plan_label: null });
    renderCard(p);
    const manage = screen.getByRole("button", { name: /Manage/ });
    await userEvent.click(manage);
    await userEvent.click(screen.getByRole("button", { name: "Replace key" }));
    expect(screen.getByPlaceholderText("Paste your API key")).toBeInTheDocument();
    await userEvent.click(manage);
    await userEvent.click(manage);
    expect(screen.queryByPlaceholderText("Paste your API key")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replace key" })).toBeInTheDocument();
  });

  it("rejected badge says Error", () => {
    renderCard(provider("claude", { status: "expired", status_reason: "test_rejected", last_test: { tested_at: "2026-12-11T11:58:00Z", ok: false, error_code: "rejected", http_status: 401 } }));
    expect(screen.getByText("Error", { selector: "[class*=status]" })).toBeInTheDocument();
    expect(screen.getByText("Error", { selector: "[class*=status]" })).toHaveAttribute("data-tone", "danger");
    expect(screen.queryByText("Sign-in expired")).not.toBeInTheDocument();
  });

  describe("sign-in", () => {
    const desconectado = (id: "claude" | "codex") =>
      provider(id, { status: "disconnected", role: null, auth_method: null, account_display: null, window: null, last_test: null });

    it("codex calls onSignIn", async () => {
      const onSignIn = vi.fn();
      const p = desconectado("codex");
      renderCard(p, { onSignIn });
      const botao = screen.getByRole("button", { name: "Sign in with ChatGPT" });
      expect(botao).toBeEnabled();
      await userEvent.click(botao);
      expect(onSignIn).toHaveBeenCalledWith(p);
    });

    it("codex without onSignIn stays disabled", () => {
      renderCard(desconectado("codex"));
      expect(screen.getByRole("button", { name: "Sign in with ChatGPT" })).toBeDisabled();
    });
  });
});
