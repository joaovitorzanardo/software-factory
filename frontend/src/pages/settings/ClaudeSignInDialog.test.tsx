import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ClaudeSignInDialog } from "./ClaudeSignInDialog";
import { provider } from "./fixtures";
import type { OAuthStart } from "./signin";
import type { ClaudeSignIn } from "./useClaudeSignIn";

type Estado = Exclude<ClaudeSignIn, { phase: "closed" }>;
type Aberto = Extract<ClaudeSignIn, { phase: "open" }>;

const flow: OAuthStart = {
  signin_id: "id-secreto",
  method: "oauth_code",
  url: "https://claude.com/cai/oauth/authorize?x=1",
  expires_at: "2026-12-12T12:10:00Z",
};

const INVALID_CODE = "This code is invalid or expired. Reopen the sign-in page to get a new one.";

function aberto(parcial: Partial<Aberto> = {}): Aberto {
  return { phase: "open", mode: "oauth", flow, flowEnded: false, opened: false, submitting: false, error: null, ...parcial };
}

function montar(state: Estado) {
  const props = {
    onStart: vi.fn(),
    onOpened: vi.fn(),
    onBack: vi.fn(),
    onUseToken: vi.fn(),
    onLeaveToken: vi.fn(),
    onSubmitCode: vi.fn(),
    onSubmitToken: vi.fn(),
    onCancel: vi.fn(),
    onDone: vi.fn(),
  };
  const r = render(<ClaudeSignInDialog state={state} {...props} />);
  const trocar = (s: Estado) => r.rerender(<ClaudeSignInDialog state={s} {...props} />);
  return { ...props, trocar, unmount: r.unmount };
}

const campo = () => screen.getByLabelText("Paste authentication code") as HTMLInputElement;

describe("ClaudeSignInDialog", () => {
  it("initial: two steps, the token link and Open disabled until the flow arrives", async () => {
    const p = montar(aberto({ flow: null }));
    expect(screen.getByRole("dialog", { name: "Sign in with Claude" })).toHaveAccessibleDescription(
      "Use your Claude subscription to connect Claude Code.",
    );
    expect(screen.getByText("Sign in to Claude")).toBeInTheDocument();
    expect(screen.getByText("A new tab opens. Come back here with the code shown after signing in.")).toBeInTheDocument();
    expect(screen.getByText("Paste the code")).toBeInTheDocument();
    expect(screen.getByText("Paste the code here to connect your account.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Paste authentication code")).toBeNull();
    expect(screen.getByRole("button", { name: /Open Claude sign-in/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "I already have a token — paste it" }));
    expect(p.onUseToken).toHaveBeenCalledTimes(1);

    p.trocar(aberto());
    const link = screen.getByRole("link", { name: /Open Claude sign-in/ });
    expect(link).toHaveAttribute("href", flow.url);
    expect(link).toHaveAttribute("target", "_blank");
    await userEvent.click(link);
    expect(p.onOpened).toHaveBeenCalledTimes(1);
  });

  it("step 2: Edit and Back call onBack; Connect is disabled when empty or blank", async () => {
    const p = montar(aberto({ opened: true }));
    expect(screen.getByText("Sign-in page opened. Return with your code.")).toBeInTheDocument();
    expect(screen.queryByText("Paste the code here to connect your account.")).toBeNull();
    expect(screen.queryByRole("button", { name: "I already have a token — paste it" })).toBeNull();
    expect(screen.getByText("Your code is used once to securely connect your account.")).toBeInTheDocument();
    expect(campo()).toHaveAttribute("placeholder", "Paste authentication code");
    expect(screen.queryByRole("link", { name: "Reopen sign-in page" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(p.onBack).toHaveBeenCalledTimes(2);

    const connect = screen.getByRole("button", { name: "Connect" });
    expect(connect).toBeDisabled();
    await userEvent.type(campo(), "   ");
    expect(connect).toBeDisabled();
    await userEvent.clear(campo());
    await userEvent.type(campo(), "abc#st");
    await userEvent.click(connect);
    expect(p.onSubmitCode).toHaveBeenCalledWith("abc#st");
    await userEvent.type(campo(), "{Enter}");
    expect(p.onSubmitCode).toHaveBeenCalledTimes(2);
  });

  it("focuses the field on step 2", () => {
    montar(aberto({ opened: true }));
    expect(campo()).toHaveFocus();
  });

  it("connecting shows the spinner and disables Connect", () => {
    montar(aberto({ opened: true, submitting: true }));
    const connect = screen.getByRole("button", { name: "Connect" });
    expect(connect).toBeDisabled();
    expect(connect).toHaveAttribute("aria-busy", "true");
  });

  it("invalid code shows the text and marks the field", () => {
    montar(aberto({ opened: true, error: "invalid_code" }));
    expect(screen.getByRole("alert")).toHaveTextContent(INVALID_CODE);
    expect(campo()).toHaveAttribute("aria-invalid", "true");
  });

  it("reopen is a link while the flow lives and a button after it ends", async () => {
    const p = montar(aberto({ opened: true, error: "invalid_code" }));
    const link = screen.getByRole("link", { name: "Reopen sign-in page" });
    expect(link).toHaveAttribute("href", flow.url);
    expect(link).toHaveAttribute("target", "_blank");
    await userEvent.click(link);
    expect(p.onOpened).toHaveBeenCalledTimes(1);

    p.trocar(aberto({ opened: true, error: "flow_ended", flowEnded: true }));
    expect(screen.queryByRole("link", { name: "Reopen sign-in page" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Reopen sign-in page" }));
    expect(p.onStart).toHaveBeenCalledTimes(1);
  });

  it("failed errors show their own text", () => {
    const p = montar(aberto({ opened: true, error: "env_managed", flowEnded: true }));
    expect(screen.getByRole("alert")).toHaveTextContent("Claude Code is set by an environment variable.");
    p.trocar(aberto({ opened: true, error: "master_key_missing", flowEnded: true }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server.",
    );
    p.trocar(aberto({ opened: true, error: "flow_ended", flowEnded: true }));
    expect(screen.getByRole("alert")).toHaveTextContent(INVALID_CODE);
  });

  it("token mode: Back calls onLeaveToken and Connect sends the token", async () => {
    const p = montar(aberto({ mode: "token" }));
    expect(screen.getByText("Paste a token")).toBeInTheDocument();
    expect(screen.queryByText("Sign in to Claude")).toBeNull();
    const token = screen.getByLabelText("Paste the token from `claude setup-token`") as HTMLInputElement;
    expect(token).toHaveFocus();
    expect(screen.getByText("claude setup-token")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(p.onLeaveToken).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(p.onCancel).toHaveBeenCalledTimes(1);

    const connect = screen.getByRole("button", { name: "Connect" });
    expect(connect).toBeDisabled();
    await userEvent.type(token, "tok-1");
    await userEvent.click(connect);
    expect(p.onSubmitToken).toHaveBeenCalledWith("tok-1");

    p.trocar(aberto({ mode: "token", error: "token_rejected" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This token was rejected. Run `claude setup-token` to get a new one.",
    );
    p.trocar(aberto({ mode: "token", error: "token_empty" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Paste a token to connect.");
  });

  it("clears the field when switching modes", async () => {
    const p = montar(aberto({ opened: true }));
    await userEvent.type(campo(), "abc");
    p.trocar(aberto({ opened: true, mode: "token" }));
    p.trocar(aberto({ opened: true }));
    expect(campo().value).toBe("");
  });

  it("Cancel, Close and Esc call onCancel", async () => {
    for (const estado of [aberto(), aberto({ opened: true })]) {
      const p = montar(estado);
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
      await userEvent.click(screen.getByRole("button", { name: "Close" }));
      await userEvent.keyboard("{Escape}");
      expect(p.onCancel).toHaveBeenCalledTimes(3);
      p.unmount();
    }
  });

  it("connected: account line or the generic text, Done focused, Esc calls onDone", async () => {
    const comConta = provider("claude", { status: "connected", auth_method: "account", account_display: "ana@x.com", plan_label: "Max" });
    const p = montar({ phase: "connected", provider: comConta });
    expect(screen.getByText("Claude Code connected")).toBeInTheDocument();
    expect(screen.getByText("Signed in as ana@x.com · Max")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Close" })).toBeNull();
    expect(screen.getByRole("button", { name: "Done" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(p.onDone).toHaveBeenCalledTimes(1);

    p.trocar({ phase: "connected", provider: provider("claude", { account_display: null, plan_label: null }) });
    expect(screen.getByText("Your Claude account is ready to use with Claude Code.")).toBeInTheDocument();
    p.trocar({ phase: "connected", provider: null });
    expect(screen.getByText("Your Claude account is ready to use with Claude Code.")).toBeInTheDocument();
  });

  it("moves focus to Done when it connects without remounting", () => {
    const p = montar(aberto({ opened: true }));
    p.trocar({ phase: "connected", provider: null });
    expect(screen.getByRole("button", { name: "Done" })).toHaveFocus();
  });

  it("never renders the code or the token", async () => {
    const p = montar(aberto({ opened: true }));
    await userEvent.type(campo(), "SECRET-CODE#st");
    expect(campo()).toHaveAttribute("type", "password");
    p.trocar(aberto({ opened: true, submitting: true }));
    expect(document.body.textContent).not.toMatch(/SECRET|id-secreto/);
    p.trocar(aberto({ opened: true, error: "invalid_code" }));
    expect(document.body.textContent).not.toMatch(/SECRET|id-secreto/);
    p.trocar(aberto({ mode: "token" }));
    const token = screen.getByLabelText("Paste the token from `claude setup-token`");
    expect(token).toHaveAttribute("type", "password");
    await userEvent.type(token, "SECRET-TOKEN");
    p.trocar(aberto({ mode: "token", error: "token_rejected" }));
    expect(document.body.textContent).not.toMatch(/SECRET|id-secreto/);
    p.trocar({ phase: "connected", provider: null });
    expect(document.body.textContent).not.toMatch(/SECRET|id-secreto/);
    expect(document.body.innerHTML).not.toMatch(/id-secreto/);
  });
});
