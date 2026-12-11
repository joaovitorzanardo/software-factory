import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ConnectionAlert } from "./ConnectionAlert";
import { provider } from "./fixtures";
import type { Provider } from "./types";

const NOW = new Date("2026-12-11T12:00:00Z");

function montar(p: Provider, props: Partial<React.ComponentProps<typeof ConnectionAlert>> = {}) {
  const onReplaceKey = vi.fn();
  const onRetry = vi.fn();
  render(<ConnectionAlert provider={p} now={NOW} busy={false} onReplaceKey={onReplaceKey} onRetry={onRetry} {...props} />);
  return { onReplaceKey, onRetry };
}

const expirada = provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z" });
const rejeitada = provider("claude", {
  status: "expired", status_reason: "test_rejected",
  last_test: { tested_at: "2026-12-11T11:58:00Z", ok: false, error_code: "auth", http_status: 401 },
});

describe("ConnectionAlert", () => {
  it("expired shows Sign in again", async () => {
    const onSignIn = vi.fn();
    montar(expirada, { onSignIn });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("Sign-in expired")).toBeInTheDocument();
    expect(screen.getByText(/sign-in expired on/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in again" }));
    expect(onSignIn).toHaveBeenCalledTimes(1);
  });

  it("disables Sign in again without onSignIn", () => {
    montar(expirada);
    expect(screen.getByRole("button", { name: "Sign in again" })).toBeDisabled();
  });

  it("rejected shows Retry", async () => {
    const { onRetry } = montar(rejeitada);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Sign in again" })).toBeInTheDocument();
  });

  it("api key rejected shows Replace key", async () => {
    const { onReplaceKey } = montar({ ...rejeitada, auth_method: "api_key" });
    expect(screen.queryByRole("button", { name: "Sign in again" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Replace key" }));
    expect(onReplaceKey).toHaveBeenCalledTimes(1);
  });

  it("nothing when connected", () => {
    montar(provider("claude"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("busy disables Retry and Replace key", () => {
    montar({ ...rejeitada, auth_method: "api_key" }, { busy: true });
    expect(screen.getByRole("button", { name: "Retry" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Replace key" })).toBeDisabled();
  });
});
