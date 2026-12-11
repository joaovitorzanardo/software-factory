import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ToastProvider } from "../../components/Toast";
import { CodexSignInDialog } from "./CodexSignInDialog";
import { provider } from "./fixtures";
import type { CodexSignIn } from "./useCodexSignIn";
import type { DeviceCodeStart } from "./signin";

type Estado = Exclude<CodexSignIn, { phase: "closed" }>;

const AGORA = new Date("2026-12-11T12:00:00Z");
const code: DeviceCodeStart = {
  signin_id: "id-secreto",
  method: "device_code",
  url: "https://auth.openai.com/codex/device",
  user_code: "ABCD-1234",
  interval: 5,
  expires_at: "2026-12-11T12:15:00Z",
};

function montar(state: Estado) {
  const props = { onOpened: vi.fn(), onRestart: vi.fn(), onCancel: vi.fn(), onDone: vi.fn() };
  render(
    <ToastProvider>
      <CodexSignInDialog state={state} {...props} />
    </ToastProvider>,
  );
  return props;
}

describe("CodexSignInDialog", () => {
  afterEach(() => vi.useRealTimers());

  describe("waiting", () => {
    it("mostra código, URL e a contagem que anda", () => {
      vi.useFakeTimers({ now: AGORA });
      montar({ phase: "waiting", code, opened: false });
      expect(screen.getByText("ABCD-1234")).toBeInTheDocument();
      expect(screen.getByText("https://auth.openai.com/codex/device")).toBeInTheDocument();
      expect(screen.getByText("Code expires in 15:00")).toBeInTheDocument();
      expect(screen.getByText("Waiting for approval…")).toBeInTheDocument();
      act(() => {
        vi.advanceTimersByTime(8000);
      });
      expect(screen.getByText("Code expires in 14:52")).toBeInTheDocument();
    });

    it("tem dois links para a página de login e ambos chamam onOpened", async () => {
      const props = montar({ phase: "waiting", code, opened: false });
      const links = screen.getAllByRole("link", { name: /Open sign-in page/ });
      expect(links).toHaveLength(2);
      for (const l of links) expect(l).toHaveAttribute("href", code.url);
      await userEvent.click(links[0]);
      await userEvent.click(links[1]);
      expect(props.onOpened).toHaveBeenCalledTimes(2);
    });

    it("o passo 1 mostra o número antes de aberto", () => {
      montar({ phase: "waiting", code, opened: false });
      expect(screen.getByText("1")).toBeInTheDocument();
    });

    it("o passo 1 vira ✓ depois de aberto", () => {
      montar({ phase: "waiting", code, opened: true });
      expect(screen.queryByText("1")).not.toBeInTheDocument();
      expect(screen.getByText("✓")).toBeInTheDocument();
    });

    it("Cancel e Close chamam onCancel", async () => {
      const props = montar({ phase: "waiting", code, opened: false });
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
      await userEvent.click(screen.getByRole("button", { name: "Close" }));
      expect(props.onCancel).toHaveBeenCalledTimes(2);
    });
  });

  describe("estados terminais", () => {
    it("expired", async () => {
      const props = montar({ phase: "expired", code, opened: false });
      expect(screen.getByRole("status")).toHaveTextContent("This code expired.");
      expect(screen.queryByText("Waiting for approval…")).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Get a new code" }));
      expect(props.onRestart).toHaveBeenCalledTimes(1);
    });

    it("denied", async () => {
      const props = montar({ phase: "denied", code, opened: true });
      expect(screen.getByText("Access was denied in the browser.")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Try again" }));
      expect(props.onRestart).toHaveBeenCalledTimes(1);
    });

    it("failed", () => {
      montar({ phase: "failed", code, opened: true });
      expect(screen.getByText("Sign-in failed.")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    });

    it("lost", () => {
      montar({ phase: "lost", code, opened: true });
      expect(screen.getByText("This sign-in is no longer valid.")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Get a new code" })).toBeInTheDocument();
    });
  });

  it("starting: só Cancel e nenhum código", () => {
    montar({ phase: "starting" });
    expect(screen.getByText("Requesting a code…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.queryByText("ABCD-1234")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  describe("connected", () => {
    it("mostra a conta, sem Close, e Done chama onDone", async () => {
      const props = montar({ phase: "connected", provider: provider("codex") });
      expect(screen.getByText("Codex connected")).toBeInTheDocument();
      expect(screen.getByText("Signed in as j•••@gmail.com · Plus plan")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Done" })).toHaveFocus();
      await userEvent.click(screen.getByRole("button", { name: "Done" }));
      expect(props.onDone).toHaveBeenCalledTimes(1);
    });

    it("o foco vai para Done quando waiting vira connected", () => {
      const props = { onOpened: vi.fn(), onRestart: vi.fn(), onCancel: vi.fn(), onDone: vi.fn() };
      const ui = (state: Estado) => (
        <ToastProvider>
          <CodexSignInDialog state={state} {...props} />
        </ToastProvider>
      );
      const { rerender } = render(ui({ phase: "waiting", code, opened: false }));
      expect(screen.queryByRole("button", { name: "Done" })).not.toBeInTheDocument();
      rerender(ui({ phase: "connected", provider: provider("codex") }));
      expect(screen.getByRole("button", { name: "Done" })).toHaveFocus();
    });

    it("Esc chama onDone", async () => {
      const props = montar({ phase: "connected", provider: null });
      await userEvent.keyboard("{Escape}");
      expect(props.onDone).toHaveBeenCalledTimes(1);
    });

    it("sem provider usa o texto genérico", () => {
      montar({ phase: "connected", provider: null });
      expect(screen.getByText("Your ChatGPT account is ready to use with Codex.")).toBeInTheDocument();
    });
  });

  it("nunca renderiza message nem signin_id", () => {
    const status = { message: "segredo-x", error: "erro-cru-x" };
    const estados: Estado[] = [
      { phase: "waiting", code, opened: false },
      { phase: "expired", code, opened: false },
      { phase: "connected", provider: provider("codex", { error: status.error }) },
    ];
    for (const e of estados) {
      const { unmount } = render(
        <ToastProvider>
          <CodexSignInDialog state={e} onOpened={() => {}} onRestart={() => {}} onCancel={() => {}} onDone={() => {}} />
        </ToastProvider>,
      );
      expect(screen.queryByText(/segredo-x|erro-cru-x|id-secreto/)).toBeNull();
      unmount();
    }
  });
});
