import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { provider, providersResponse } from "./fixtures";
import { SettingsPage } from "./SettingsPage";
import type { ProvidersResponse } from "./types";
import { PROVIDERS_POLL_MS } from "./useProviders";

const LISTA = "/api/providers";
const CONFIG = "/api/providers/config";
const CREDENCIAL = "/api/providers/claude/credential";
const AVISO_PRIMARIO = "Primary provider isn't connected.";
const IMPACTO = "Failover is off. Tasks that use Claude Code will stop until you connect a provider again.";

const fetchMock = vi.fn();
// Resposta de cada rota (`MÉTODO caminho`); o teste troca a que interessa.
let rotas: Record<string, () => Response | Promise<Response>>;

// Só o que o cliente usa: resolve em microtasks, sem esperar I/O real do corpo.
function resposta(status: number, corpo?: unknown): Response {
  return { status, ok: status >= 200 && status < 300, json: async () => structuredClone(corpo) } as Response;
}

const ok = (partial: Partial<ProvidersResponse> = {}) => () => resposta(200, providersResponse(partial));

function pendente() {
  let resolver!: (r: Response) => void;
  const promessa = new Promise<Response>((r) => (resolver = r));
  return { promessa, resolver: (r: Response) => act(async () => resolver(r)) };
}

function chamadas(method: string, path: string): RequestInit[] {
  return fetchMock.mock.calls
    .filter(([p, init]) => p === path && (init?.method ?? "GET") === method)
    .map(([, init]) => init as RequestInit);
}

// Tempo parado: escoa tudo que já pode resolver, sem deixar toast expirar nem polling disparar.
const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

async function abrir() {
  const pagina = render(
    <AuthProvider>
      <ToastProvider>
        <SettingsPage />
      </ToastProvider>
    </AuthProvider>,
  );
  await avancar(0);
  return pagina;
}

// Como no navegador, o clique foca o botão antes.
async function clicar(nome: string, dentro: HTMLElement = document.body) {
  const botao = within(dentro).getByRole("button", { name: nome });
  botao.focus();
  fireEvent.click(botao);
  await avancar(0);
}

// O user-event passa pelo asyncWrapper do RTL, que espera um setTimeout(0): com o relógio parado,
// ele só termina se o tempo andar junto.
async function usar(acao: () => Promise<void>) {
  const feito = acao();
  await avancar(0);
  await feito;
}

const cards = () => screen.getAllByRole("region").map((s) => s.getAttribute("aria-label"));

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-11T12:00:00Z"));
  rotas = { [`GET ${LISTA}`]: ok() };
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (path: string, init?: RequestInit) => {
    return rotas[`${init?.method ?? "GET"} ${path}`]?.() ?? resposta(404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("SettingsPage", () => {
  it("heading and tabs", async () => {
    await abrir();
    expect(screen.getByRole("heading", { level: 1, name: "AI providers" })).toBeInTheDocument();
    expect(screen.getByText("Choose the providers that run your tasks and manage their connections.")).toBeInTheDocument();
    const abas = within(screen.getByRole("navigation", { name: "Settings" }));
    expect(abas.getByText("AI providers")).toHaveAttribute("aria-current", "page");
    expect(abas.getByText("General")).toHaveAttribute("aria-disabled", "true");
    expect(abas.getByText("Integrations")).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("heading", { level: 2, name: "Task providers" })).toBeInTheDocument();
  });

  it("primary first", async () => {
    rotas[`GET ${LISTA}`] = ok({
      config: { primary: "codex", fallback: "claude", failover: true },
      providers: [provider("claude", { role: "fallback" }), provider("codex", { role: "primary" })],
    });
    await abrir();
    expect(cards()).toEqual(["Codex", "Claude Code"]);
  });

  it("shows the second provider without a fallback", async () => {
    rotas[`GET ${LISTA}`] = ok({
      config: { primary: "claude", fallback: null, failover: false },
      providers: [provider("claude"), provider("codex", { role: null })],
    });
    await abrir();
    expect(cards()).toEqual(["Claude Code", "Codex"]);
    expect(screen.queryByText("Fallback")).not.toBeInTheDocument();
  });

  it("swaps the order keeping each card's panel", async () => {
    await abrir();
    await clicar("Manage", screen.getByRole("region", { name: "Claude Code" }));
    const put = pendente();
    rotas[`PUT ${CONFIG}`] = () => put.promessa;
    await clicar("Swap order");
    expect(cards()).toEqual(["Codex", "Claude Code"]);
    expect(screen.getByRole("button", { name: "Swap order" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("switch")).toHaveAttribute("aria-disabled", "true");
    expect(within(screen.getByRole("region", { name: "Claude Code" })).getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
    expect(JSON.parse(chamadas("PUT", CONFIG)[0].body as string)).toEqual({ primary: "codex", fallback: "claude", failover: true });
  });

  it("toggles the failover", async () => {
    await abrir();
    const put = pendente();
    rotas[`PUT ${CONFIG}`] = () => put.promessa;
    fireEvent.click(screen.getByRole("switch", { name: "Automatic failover" }));
    await avancar(0);
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(JSON.parse(chamadas("PUT", CONFIG)[0].body as string)).toEqual({ primary: "claude", fallback: "codex", failover: false });
  });

  describe("focus stays on the control used", () => {
    const trocar = () => screen.getByRole("button", { name: "Swap order" });
    const chave = () => screen.getByRole("switch", { name: "Automatic failover" });

    it("Swap order", async () => {
      await abrir();
      const put = pendente();
      rotas[`PUT ${CONFIG}`] = () => put.promessa;
      trocar().focus();
      fireEvent.click(trocar());
      await avancar(0);
      expect(cards()).toEqual(["Codex", "Claude Code"]);
      expect(document.activeElement).toBe(trocar());
      // Ocupado: parece desabilitado, mas segura o foco e ignora o clique.
      expect(trocar()).toHaveAttribute("aria-disabled", "true");
      fireEvent.click(trocar());
      await avancar(0);
      expect(chamadas("PUT", CONFIG)).toHaveLength(1);
      rotas[`GET ${LISTA}`] = ok({
        config: { primary: "codex", fallback: "claude", failover: true },
        providers: [provider("claude", { role: "fallback" }), provider("codex", { role: "primary" })],
      });
      await put.resolver(ok({ config: { primary: "codex", fallback: "claude", failover: true } })());
      await avancar(0);
      expect(trocar()).not.toHaveAttribute("aria-disabled", "true");
      expect(document.activeElement).toBe(trocar());
    });

    it.each(["click", " ", "{Enter}"])("failover switch (%s)", async (tecla) => {
      const user = userEvent.setup({ delay: null });
      await abrir();
      const put = pendente();
      rotas[`PUT ${CONFIG}`] = () => put.promessa;
      chave().focus();
      await usar(() => (tecla === "click" ? user.click(chave()) : user.keyboard(tecla)));
      await avancar(0);
      expect(chamadas("PUT", CONFIG)).toHaveLength(1);
      expect(chave()).toHaveAttribute("aria-checked", "false");
      expect(chave()).toHaveAttribute("aria-disabled", "true");
      expect(document.activeElement).toBe(chave());
      await usar(() => user.keyboard(" "));
      expect(chamadas("PUT", CONFIG)).toHaveLength(1);
      await put.resolver(ok({ config: { primary: "claude", fallback: "codex", failover: false } })());
      await avancar(0);
      expect(document.activeElement).toBe(chave());
    });
  });

  it.each(["primary", "failover", "paused", "stopped"] as const)("task line: %s", async (state) => {
    rotas[`GET ${LISTA}`] = ok({ tasks: { state, text: "Where tasks run.", resumes_at: null } });
    await abrir();
    expect(screen.getByText("Where tasks run.")).toHaveAttribute("data-state", state);
  });

  it.each([
    ["2026-12-11T14:30:00Z", "Tasks are paused. Resumes 14:30."],
    ["2026-12-13T14:30:00Z", "Tasks are paused. Resumes Dec 13, 14:30."],
  ])("paused shows when it resumes: %s", async (resumes_at, texto) => {
    rotas[`GET ${LISTA}`] = ok({ tasks: { state: "paused", text: "Tasks are paused.", resumes_at } });
    await abrir();
    expect(screen.getByText(texto)).toHaveAttribute("data-state", "paused");
  });

  it("primary not connected", async () => {
    rotas[`GET ${LISTA}`] = ok({ providers: [provider("claude", { status: "disconnected" }), provider("codex")] });
    await abrir();
    const aviso = screen.getByText(AVISO_PRIMARIO);
    const [primeiro] = screen.getAllByRole("region");
    expect(primeiro.compareDocumentPosition(aviso)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(aviso.compareDocumentPosition(screen.getByRole("switch"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    rotas[`GET ${LISTA}`] = ok();
    await avancar(PROVIDERS_POLL_MS);
    expect(screen.queryByText(AVISO_PRIMARIO)).not.toBeInTheDocument();
  });

  it("loading", async () => {
    const get = pendente();
    rotas[`GET ${LISTA}`] = () => get.promessa;
    await abrir();
    expect(screen.getByRole("status")).toHaveTextContent("Loading providers…");
    await get.resolver(ok()());
    expect(screen.queryByText("Loading providers…")).not.toBeInTheDocument();
    expect(cards()).toHaveLength(2);
  });

  it("load error", async () => {
    rotas[`GET ${LISTA}`] = () => resposta(500);
    await abrir();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load providers");
    expect(screen.queryByText("Loading providers…")).not.toBeInTheDocument();
    rotas[`GET ${LISTA}`] = ok();
    await clicar("Try again");
    expect(screen.queryByText("Couldn't load providers")).not.toBeInTheDocument();
    expect(cards()).toHaveLength(2);
  });

  it("401 leaves it to the AuthNotice", async () => {
    rotas[`GET ${LISTA}`] = () => resposta(401);
    await abrir();
    expect(chamadas("GET", LISTA)).toHaveLength(1);
    expect(screen.queryByText("Couldn't load providers")).not.toBeInTheDocument();
    expect(screen.queryByText("Loading providers…")).not.toBeInTheDocument();
  });

  it("keeps data when a poll fails", async () => {
    await abrir();
    rotas[`GET ${LISTA}`] = () => resposta(500);
    await avancar(PROVIDERS_POLL_MS);
    expect(chamadas("GET", LISTA)).toHaveLength(2);
    expect(cards()).toHaveLength(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  describe("disconnect", () => {
    async function pedir() {
      rotas[`GET ${LISTA}`] = ok({
        providers: [provider("claude", { disconnect_impact: { code: "stops_tasks", text: IMPACTO } }), provider("codex")],
      });
      await abrir();
      const card = screen.getByRole("region", { name: "Claude Code" });
      await clicar("Manage", card);
      await clicar("Disconnect", card);
      return screen.getByRole("dialog", { name: "Disconnect provider" });
    }

    it("disconnect asks first", async () => {
      const dialogo = await pedir();
      expect(within(dialogo).getByText(IMPACTO)).toBeInTheDocument();
      await clicar("Cancel", dialogo);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(chamadas("DELETE", CREDENCIAL)).toHaveLength(0);
    });

    it.each([204, 500])("disconnect confirms (%s)", async (status) => {
      const del = pendente();
      rotas[`DELETE ${CREDENCIAL}`] = () => del.promessa;
      const dialogo = await pedir();
      await clicar("Disconnect", dialogo);
      expect(chamadas("DELETE", CREDENCIAL)).toHaveLength(1);
      expect(within(dialogo).getByRole("button", { name: "Cancel" })).toBeDisabled();
      expect(within(dialogo).getByRole("button", { name: "Disconnect" })).toBeDisabled();

      // O texto não muda com o polling no meio.
      rotas[`GET ${LISTA}`] = ok({ providers: [provider("claude", { status: "disconnected" }), provider("codex")] });
      await avancar(PROVIDERS_POLL_MS);
      expect(within(dialogo).getByText(IMPACTO)).toBeInTheDocument();

      await del.resolver(resposta(status));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("focus goes to the card, which keeps it after the reload", async () => {
      const dialogo = await pedir();
      const get = pendente();
      rotas[`GET ${LISTA}`] = () => get.promessa;
      rotas[`DELETE ${CREDENCIAL}`] = () => resposta(204);
      await clicar("Disconnect", dialogo);
      await avancar(0);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      const card = screen.getByRole("region", { name: "Claude Code" });
      expect(document.activeElement).toBe(card);
      await get.resolver(ok({ providers: [provider("claude", { status: "disconnected" }), provider("codex")] })());
      await avancar(0);
      expect(within(card).queryByRole("button", { name: "Disconnect" })).not.toBeInTheDocument();
      expect(document.activeElement).toBe(card);
    });

    it("a failed disconnect gives focus back to the button", async () => {
      const dialogo = await pedir();
      rotas[`DELETE ${CREDENCIAL}`] = () => resposta(500);
      await clicar("Disconnect", dialogo);
      await avancar(0);
      const card = screen.getByRole("region", { name: "Claude Code" });
      expect(document.activeElement).toBe(within(card).getByRole("button", { name: "Disconnect" }));
    });
  });

  describe("manage panel", () => {
    const TESTE = "/api/providers/claude/test";
    const claudeCard = () => screen.getByRole("region", { name: "Claude Code" });

    it("tests the connection from the panel", async () => {
      await abrir();
      await clicar("Manage", claudeCard());
      rotas[`POST ${TESTE}`] = () => resposta(200, { ok: true, auth_error: false, error_code: null, http_status: null, tested_at: "2026-12-11T12:00:00Z" });
      rotas[`GET ${LISTA}`] = ok({
        providers: [provider("claude", { last_test: { tested_at: "2026-12-11T12:00:00Z", ok: true, error_code: null, http_status: null } }), provider("codex")],
      });
      await clicar("Test connection", claudeCard());
      expect(chamadas("POST", TESTE)).toHaveLength(1);
      expect(screen.getByText("Claude Code connection works")).toBeInTheDocument();
      expect(within(claudeCard()).getByText(/Last tested just now/)).toBeInTheDocument();
    });

    it("switches to API key and saves", async () => {
      const user = userEvent.setup({ delay: null });
      await abrir();
      await clicar("Manage", claudeCard());
      await usar(() => user.click(within(claudeCard()).getByRole("combobox", { name: /Authentication method/ })));
      await usar(() => user.click(screen.getByRole("option", { name: "API key" })));
      const dialogo = screen.getByRole("dialog", { name: "Switch to API key?" });
      await clicar("Switch to API key", dialogo);
      const calls: string[] = [];
      rotas[`PUT ${CREDENCIAL}`] = () => (calls.push("PUT"), resposta(200, {}));
      rotas[`POST ${TESTE}`] = () => (calls.push("POST"), resposta(200, { ok: true, auth_error: false, error_code: null, http_status: null, tested_at: "2026-12-11T12:00:00Z" }));
      await usar(() => user.type(within(claudeCard()).getByPlaceholderText("Paste your API key"), "sk-ant-segredo"));
      await clicar("Save key", claudeCard());
      await avancar(0);
      expect(calls).toEqual(["PUT", "POST"]);
      expect(JSON.parse(chamadas("PUT", CREDENCIAL)[0].body as string)).toEqual({ kind: "api_key", value: "sk-ant-segredo" });
      expect(screen.getByText("API key saved")).toBeInTheDocument();
      expect(document.body).not.toHaveTextContent("sk-ant-segredo");
    });
  });

  it("never shows secrets", async () => {
    rotas[`GET ${LISTA}`] = ok({
      providers: [
        { ...provider("claude"), account: "joao@example.com", last_test: { tested_at: "2026-12-11T11:58:00Z", ok: true, error_code: null, http_status: null, message: "segredo sk-xyz" } } as ReturnType<typeof provider>,
        provider("codex"),
      ],
    });
    await abrir();
    await clicar("Manage", screen.getByRole("region", { name: "Claude Code" }));
    expect(cards()).toHaveLength(2);
    expect(document.body).not.toHaveTextContent("joao@example.com");
    expect(document.body).not.toHaveTextContent("segredo");
    expect(document.body).not.toHaveTextContent("sk-xyz");
  });

  describe("Codex sign-in", () => {
    const INICIO = "/api/providers/codex/signin";
    const S1 = `${INICIO}/s1`;
    const desconectado = provider("codex", {
      status: "disconnected",
      role: null,
      auth_method: null,
      account_display: null,
      window: null,
      last_test: null,
    });
    const codigo = {
      signin_id: "s1",
      method: "device_code",
      url: "https://auth.openai.com/codex/device",
      user_code: "ABCD-1234",
      interval: 5,
      expires_at: "2026-12-11T12:15:00Z",
    };

    beforeEach(() => {
      rotas[`GET ${LISTA}`] = ok({
        config: { primary: "claude", fallback: null, failover: false },
        providers: [provider("claude"), desconectado],
      });
      rotas[`POST ${INICIO}`] = () => resposta(200, codigo);
      rotas[`GET ${S1}`] = () => resposta(200, { state: "pending", message: null, error: null });
      rotas[`DELETE ${S1}`] = () => resposta(204);
    });

    async function entrar() {
      await abrir();
      await clicar("Sign in with ChatGPT");
    }

    it("both cards get the sign-in", async () => {
      rotas[`GET ${LISTA}`] = ok({
        config: { primary: "codex", fallback: null, failover: false },
        providers: [provider("claude", { status: "disconnected", role: null, auth_method: null, account_display: null, window: null, last_test: null }), desconectado],
      });
      await abrir();
      expect(screen.getByRole("button", { name: "Sign in with Claude" })).toBeEnabled();
      expect(screen.getByRole("button", { name: "Sign in with ChatGPT" })).toBeEnabled();
    });

    it("opens the dialog with the code", async () => {
      await entrar();
      const dialogo = screen.getByRole("dialog", { name: "Sign in with ChatGPT" });
      expect(within(dialogo).getByText("ABCD-1234")).toBeInTheDocument();
      expect(chamadas("POST", INICIO)).toHaveLength(1);
    });

    it("connected reloads the list at once and Done closes the dialog", async () => {
      await entrar();
      rotas[`GET ${S1}`] = () => resposta(200, { state: "connected", message: null, error: null, provider: provider("codex") });
      const antes = chamadas("GET", LISTA).length;
      await avancar(5_000);
      expect(screen.getByText("Codex connected")).toBeInTheDocument();
      expect(chamadas("GET", LISTA).length).toBe(antes + 1);
      await clicar("Done");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(document.activeElement).toBe(screen.getByRole("region", { name: "Codex" }));
    });

    it("Cancel while waiting deletes the sign-in and closes", async () => {
      await entrar();
      await clicar("Cancel");
      expect(chamadas("DELETE", S1)).toHaveLength(1);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  describe("Claude sign-in", () => {
    const INICIO = "/api/providers/claude/signin";
    const S1 = `${INICIO}/s1`;
    const TESTE = "/api/providers/claude/test";
    const desconectado = provider("claude", {
      status: "disconnected",
      auth_method: null,
      account_display: null,
      plan_label: null,
      window: null,
      last_test: null,
    });
    const conectado = provider("claude", { account_display: null, plan_label: null });
    const claudeCard = () => screen.getByRole("region", { name: "Claude Code" });

    beforeEach(() => {
      rotas[`GET ${LISTA}`] = ok({ providers: [desconectado, provider("codex")] });
      rotas[`POST ${INICIO}`] = () =>
        resposta(200, { signin_id: "s1", method: "oauth_code", url: "https://claude.com/cai/oauth/authorize?x", expires_at: "2026-12-11T12:10:00Z" });
      rotas[`POST ${S1}/code`] = () => resposta(200, { state: "connected", message: "ok", error: null, provider: conectado });
      rotas[`PUT ${CREDENCIAL}`] = () => resposta(200, conectado);
      rotas[`POST ${TESTE}`] = () => resposta(200, { ok: true, auth_error: false, error_code: null, http_status: 200, tested_at: "2026-12-11T12:00:00Z" });
      rotas[`DELETE ${S1}`] = () => resposta(204);
    });

    it("Claude: open, paste the code and connect without reloading the page", async () => {
      await abrir();
      await clicar("Sign in with Claude");
      const dialogo = screen.getByRole("dialog", { name: "Sign in with Claude" });
      const link = within(dialogo).getByRole("link", { name: /Open Claude sign-in/ });
      act(() => {
        link.focus();
        fireEvent.click(link);
      });
      await avancar(0);
      fireEvent.change(within(dialogo).getByLabelText("Paste authentication code"), { target: { value: "abc#st" } });
      const antes = chamadas("GET", LISTA).length;
      rotas[`GET ${LISTA}`] = ok({ providers: [conectado, provider("codex")] });
      await clicar("Connect", dialogo);
      expect(chamadas("POST", `${S1}/code`)[0].body).toBe(JSON.stringify({ code: "abc#st" }));
      expect(screen.getByText("Claude Code connected")).toBeInTheDocument();
      expect(chamadas("GET", LISTA).length).toBe(antes + 1);
      await clicar("Done");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(document.activeElement).toBe(claudeCard());
    });

    it("Claude: a pasted token connects", async () => {
      await abrir();
      await clicar("Sign in with Claude");
      const dialogo = screen.getByRole("dialog", { name: "Sign in with Claude" });
      await clicar("I already have a token — paste it", dialogo);
      fireEvent.change(within(dialogo).getByLabelText("Paste the token from `claude setup-token`"), { target: { value: "tok" } });
      await clicar("Connect", dialogo);
      expect(chamadas("PUT", CREDENCIAL)[0].body).toBe(JSON.stringify({ kind: "account", value: "tok" }));
      expect(chamadas("POST", TESTE)).toHaveLength(1);
      expect(screen.getByText("Claude Code connected")).toBeInTheDocument();
    });

    it("Reconnect in Manage opens the Claude dialog", async () => {
      rotas[`GET ${LISTA}`] = ok({ providers: [provider("claude"), provider("codex")] });
      await abrir();
      await clicar("Manage", claudeCard());
      await clicar("Reconnect", claudeCard());
      expect(screen.getByRole("dialog", { name: "Sign in with Claude" })).toBeInTheDocument();
      expect(chamadas("POST", INICIO)).toHaveLength(1);
    });
  });
});
