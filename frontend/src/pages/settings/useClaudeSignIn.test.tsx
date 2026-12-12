import { act, fireEvent, renderHook, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { provider } from "./fixtures";
import type { OAuthStart } from "./signin";
import { useClaudeSignIn } from "./useClaudeSignIn";

const INICIO = "/api/providers/claude/signin";
const S1 = `${INICIO}/s1`;
const CRED = "/api/providers/claude/credential";
const TESTE = "/api/providers/claude/test";

const fetchMock = vi.fn();
let desvios: Record<string, Array<Response | Promise<Response>>>;

function resposta(status: number, corpo?: unknown): Response {
  return { status, ok: status >= 200 && status < 300, json: async () => structuredClone(corpo) } as Response;
}

function pendente() {
  let resolver!: (r: Response) => void;
  const promessa = new Promise<Response>((r) => (resolver = r));
  return { promessa, resolver: (r: Response) => act(async () => resolver(r)) };
}

function desviar(method: string, path: string, ...respostas: Array<Response | Promise<Response>>) {
  (desvios[`${method} ${path}`] ??= []).push(...respostas);
}

function chamadas(method: string, path: string): RequestInit[] {
  return fetchMock.mock.calls
    .filter(([p, init]) => p === path && (init?.method ?? "GET") === method)
    .map(([, init]) => init as RequestInit);
}

const fluxo = (id = "s1"): OAuthStart => ({
  signin_id: id,
  method: "oauth_code",
  url: `https://claude.com/cai/oauth/authorize?${id}`,
  expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
});

const conta = provider("claude", { status: "connected", auth_method: "account" });
const CONECTADO = { state: "connected", message: "ok", error: null, provider: conta };
const INVALIDO = { detail: { state: "pending", error: "invalid_code", message: "x" }, error: "invalid_code" };
const testeOk = { ok: true, auth_error: false, error_code: null, http_status: 200, tested_at: "2026-12-12T00:00:00Z" };

function Wrapper({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <ToastProvider>{children}</ToastProvider>
    </AuthProvider>
  );
}

const assentar = () => act(async () => void (await new Promise((r) => setTimeout(r, 0))));

async function montar() {
  const onConnected = vi.fn();
  const hook = renderHook(() => useClaudeSignIn(onConnected), { wrapper: Wrapper });
  await assentar();
  return { ...hook, onConnected };
}

type Hook = Awaited<ReturnType<typeof montar>>;

async function iniciar(hook: Hook) {
  act(() => hook.result.current.start());
  await assentar();
}

async function rodar(hook: Hook, f: (h: ReturnType<typeof useClaudeSignIn>) => void) {
  act(() => f(hook.result.current));
  await assentar();
}

const aberto = (hook: Hook) => {
  const s = hook.result.current.state;
  if (s.phase !== "open") throw new Error(`fase ${s.phase}`);
  return s;
};

async function clicar(mensagem: string, botao: string) {
  const toast = screen.getByText(mensagem).parentElement!;
  fireEvent.click(within(toast).getByText(botao));
  await assentar();
}

beforeEach(() => {
  desvios = {};
  fetchMock.mockReset();
  fetchMock.mockImplementation((path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const desvio = desvios[`${method} ${path}`]?.shift();
    if (desvio) return Promise.resolve(desvio);
    if (method === "POST" && path === INICIO) return Promise.resolve(resposta(200, fluxo()));
    if (method === "POST" && path === `${S1}/code`) return Promise.resolve(resposta(200, CONECTADO));
    if (method === "PUT" && path === CRED) return Promise.resolve(resposta(200, conta));
    if (method === "POST" && path === TESTE) return Promise.resolve(resposta(200, testeOk));
    if (method === "DELETE") return Promise.resolve(resposta(204));
    return Promise.resolve(resposta(404));
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useClaudeSignIn", () => {
  it("starts open with a null flow and fills it after the POST", async () => {
    const hook = await montar();
    const post = pendente();
    desviar("POST", INICIO, post.promessa);
    act(() => hook.result.current.start());
    expect(hook.result.current.state).toEqual({
      phase: "open",
      mode: "oauth",
      flow: null,
      flowEnded: false,
      opened: false,
      submitting: false,
      error: null,
    });
    await post.resolver(resposta(200, fluxo()));
    expect(aberto(hook).flow?.signin_id).toBe("s1");
    expect(chamadas("POST", INICIO)[0].headers).toMatchObject({ "X-Factory-UI": "1" });
  });

  it("sends one start POST at a time", async () => {
    const hook = await montar();
    const post = pendente();
    desviar("POST", INICIO, post.promessa);
    act(() => hook.result.current.start());
    act(() => hook.result.current.start());
    expect(chamadas("POST", INICIO)).toHaveLength(1);
    await post.resolver(resposta(200, fluxo()));
  });

  it("start errors: 409, 503 and others close with the right toast", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(409, { error: "env_managed" }));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    const t409 = screen.getByText("Claude Code is set by an environment variable.").parentElement!;
    expect(within(t409).queryByRole("button", { name: "Retry" })).toBeNull();

    desviar("POST", INICIO, resposta(503, { error: "master_key_missing" }));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    screen.getByText("Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server.");

    desviar("POST", INICIO, resposta(500));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    const antes = chamadas("POST", INICIO).length;
    await clicar("Couldn't start sign-in", "Retry");
    expect(chamadas("POST", INICIO)).toHaveLength(antes + 1);
    expect(aberto(hook).flow?.signin_id).toBe("s1");
  });

  it("a 401 on start closes silently", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(401));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(screen.queryByText("Couldn't start sign-in")).toBeNull();
  });

  it("markOpened goes to step 2 and back returns with no error", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    expect(aberto(hook).opened).toBe(true);
    desviar("POST", `${S1}/code`, resposta(400, INVALIDO));
    await rodar(hook, (h) => h.submitCode("x#y"));
    expect(aberto(hook).error).toBe("invalid_code");
    await rodar(hook, (h) => h.back());
    expect(aberto(hook)).toMatchObject({ opened: false, error: null });
  });

  it("submitCode posts the trimmed code and connects", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    await rodar(hook, (h) => h.submitCode("  abc#st  "));
    expect(chamadas("POST", `${S1}/code`)[0].body).toBe(JSON.stringify({ code: "abc#st" }));
    expect(hook.result.current.state).toEqual({ phase: "connected", provider: conta });
    expect(hook.onConnected).toHaveBeenCalledTimes(1);
  });

  it("sends one code at a time", async () => {
    const hook = await montar();
    await iniciar(hook);
    const post = pendente();
    desviar("POST", `${S1}/code`, post.promessa);
    act(() => hook.result.current.submitCode("a#b"));
    act(() => hook.result.current.submitCode("a#b"));
    expect(chamadas("POST", `${S1}/code`)).toHaveLength(1);
    expect(aberto(hook).submitting).toBe(true);
    await post.resolver(resposta(400, INVALIDO));
    expect(aberto(hook).submitting).toBe(false);
  });

  it("a 400 invalid_code keeps the flow and flags the error", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("POST", `${S1}/code`, resposta(400, INVALIDO));
    await rodar(hook, (h) => h.submitCode("a#b"));
    expect(aberto(hook)).toMatchObject({ error: "invalid_code", flowEnded: false, submitting: false });
  });

  it("a 422 on the code is treated as an invalid code", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("POST", `${S1}/code`, resposta(422, { error: "invalid_body" }));
    await rodar(hook, (h) => h.submitCode("a#b"));
    expect(aberto(hook)).toMatchObject({ error: "invalid_code", flowEnded: false });
  });

  it("expired, 404 and a generic failed end the flow", async () => {
    for (const r of [
      resposta(200, { state: "expired", message: "m", error: "expired" }),
      resposta(404, { error: "signin_not_found" }),
      resposta(200, { state: "failed", message: "m", error: "invalid_credential" }),
    ]) {
      const hook = await montar();
      await iniciar(hook);
      desviar("POST", `${S1}/code`, r);
      await rodar(hook, (h) => h.submitCode("a#b"));
      expect(aberto(hook)).toMatchObject({ error: "flow_ended", flowEnded: true, submitting: false });
      hook.unmount();
    }
  });

  it("failed with env_managed or master_key_missing maps to those errors", async () => {
    for (const erro of ["env_managed", "master_key_missing"] as const) {
      const hook = await montar();
      await iniciar(hook);
      desviar("POST", `${S1}/code`, resposta(200, { state: "failed", message: "m", error: erro }));
      await rodar(hook, (h) => h.submitCode("a#b"));
      expect(aberto(hook)).toMatchObject({ error: erro, flowEnded: true });
      hook.unmount();
    }
  });

  it("a 502 or network error on the code toasts Retry that resends the same code", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("POST", `${S1}/code`, resposta(502, { error: "provider_unavailable" }));
    await rodar(hook, (h) => h.submitCode(" a#b "));
    expect(aberto(hook)).toMatchObject({ error: null, submitting: false });
    await clicar("Couldn't connect Claude Code", "Retry");
    const corpos = chamadas("POST", `${S1}/code`).map((c) => c.body);
    expect(corpos).toEqual([JSON.stringify({ code: "a#b" }), JSON.stringify({ code: "a#b" })]);
    expect(hook.result.current.state.phase).toBe("connected");
  });

  it("a network failure on the code toasts too", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("POST", `${S1}/code`, Promise.reject(new TypeError("rede")) as unknown as Promise<Response>);
    await rodar(hook, (h) => h.submitCode("a#b"));
    screen.getByText("Couldn't connect Claude Code");
    expect(aberto(hook)).toMatchObject({ error: null, submitting: false });
  });

  it("reopen after expired starts a new flow", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    desviar("POST", `${S1}/code`, resposta(200, { state: "expired", message: "m", error: "expired" }));
    await rodar(hook, (h) => h.submitCode("a#b"));
    desviar("POST", INICIO, resposta(200, fluxo("s2")));
    await rodar(hook, (h) => h.start());
    expect(chamadas("POST", INICIO)).toHaveLength(2);
    expect(aberto(hook)).toMatchObject({ opened: false, flowEnded: false, error: null });
    expect(aberto(hook).flow?.signin_id).toBe("s2");
  });

  it("back or leaving the token after the flow ended starts a new flow", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    desviar("POST", `${S1}/code`, resposta(200, { state: "expired", message: "m", error: "expired" }));
    await rodar(hook, (h) => h.submitCode("a#b"));
    desviar("POST", INICIO, resposta(200, fluxo("s2")));
    await rodar(hook, (h) => h.back());
    expect(chamadas("POST", INICIO)).toHaveLength(2);
    expect(aberto(hook)).toMatchObject({ opened: false, flowEnded: false, error: null });
    expect(aberto(hook).flow?.signin_id).toBe("s2");

    await rodar(hook, (h) => h.markOpened());
    desviar("POST", `${INICIO}/s2/code`, resposta(404, { detail: "not found" }));
    await rodar(hook, (h) => h.submitCode("a#b"));
    await rodar(hook, (h) => h.useToken());
    desviar("POST", INICIO, resposta(200, fluxo("s3")));
    await rodar(hook, (h) => h.leaveToken());
    expect(chamadas("POST", INICIO)).toHaveLength(3);
    expect(aberto(hook)).toMatchObject({ mode: "oauth", flowEnded: false, error: null });
    expect(aberto(hook).flow?.signin_id).toBe("s3");
  });

  it("a new submit clears the previous error", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    desviar("POST", `${S1}/code`, resposta(400, INVALIDO));
    await rodar(hook, (h) => h.submitCode("a#b"));
    expect(aberto(hook).error).toBe("invalid_code");
    const res = pendente();
    desviar("POST", `${S1}/code`, res.promessa);
    await rodar(hook, (h) => h.submitCode("c#d"));
    expect(aberto(hook)).toMatchObject({ submitting: true, error: null });
    await res.resolver(resposta(200, CONECTADO));
  });

  it("submitToken puts the token, tests and connects", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.useToken());
    expect(aberto(hook).mode).toBe("token");
    await rodar(hook, (h) => h.submitToken("  tok  "));
    expect(chamadas("PUT", CRED)[0].body).toBe(JSON.stringify({ kind: "account", value: "tok" }));
    expect(chamadas("POST", TESTE)).toHaveLength(1);
    expect(hook.result.current.state).toEqual({ phase: "connected", provider: conta });
    expect(hook.onConnected).toHaveBeenCalledTimes(1);
    expect(chamadas("DELETE", S1)).toHaveLength(1);
  });

  it("keeps submitting until the token test returns", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.useToken());
    const teste = pendente();
    desviar("POST", TESTE, teste.promessa);
    await rodar(hook, (h) => h.submitToken("tok"));
    expect(aberto(hook).submitting).toBe(true);
    act(() => hook.result.current.submitToken("tok"));
    expect(chamadas("PUT", CRED)).toHaveLength(1);
    await teste.resolver(resposta(200, testeOk));
    expect(hook.result.current.state.phase).toBe("connected");
  });

  it("a token rejected by the test is deleted and shows the error", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.useToken());
    desviar("POST", TESTE, resposta(200, { ...testeOk, ok: false, auth_error: true }));
    await rodar(hook, (h) => h.submitToken("tok"));
    expect(chamadas("DELETE", CRED)).toHaveLength(1);
    expect(aberto(hook)).toMatchObject({ mode: "token", error: "token_rejected", submitting: false });
    expect(hook.onConnected).not.toHaveBeenCalled();
  });

  it("a test that fails without auth_error still connects", async () => {
    for (const r of [
      () => resposta(200, { ...testeOk, ok: false, auth_error: false }),
      () => Promise.reject(new TypeError("rede")) as unknown as Promise<Response>,
    ]) {
      const hook = await montar();
      await iniciar(hook);
      await rodar(hook, (h) => h.useToken());
      desviar("POST", TESTE, r());
      await rodar(hook, (h) => h.submitToken("tok"));
      expect(hook.result.current.state.phase).toBe("connected");
      expect(hook.onConnected).toHaveBeenCalledTimes(1);
      hook.unmount();
    }
  });

  it("token PUT errors: 409, 503, 422 inline and network toasts Retry", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.useToken());
    for (const [status, erro] of [
      [409, "env_managed"],
      [503, "master_key_missing"],
      [422, "token_empty"],
    ] as const) {
      desviar("PUT", CRED, resposta(status, {}));
      await rodar(hook, (h) => h.submitToken("tok"));
      expect(aberto(hook)).toMatchObject({ error: erro, submitting: false });
    }
    desviar("PUT", CRED, resposta(500));
    await rodar(hook, (h) => h.submitToken("tok"));
    expect(aberto(hook)).toMatchObject({ error: null, submitting: false });
    await clicar("Couldn't connect Claude Code", "Retry");
    expect(chamadas("PUT", CRED).at(-1)!.body).toBe(JSON.stringify({ kind: "account", value: "tok" }));
    expect(hook.result.current.state.phase).toBe("connected");
  });

  it("useToken and leaveToken keep the OAuth flow", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    await rodar(hook, (h) => h.useToken());
    await rodar(hook, (h) => h.leaveToken());
    expect(aberto(hook)).toMatchObject({ mode: "oauth", opened: true });
    expect(aberto(hook).flow?.signin_id).toBe("s1");
    expect(chamadas("DELETE", S1)).toHaveLength(0);
  });

  it("the flow still arrives when switching to token before the POST answers", async () => {
    const hook = await montar();
    const post = pendente();
    desviar("POST", INICIO, post.promessa);
    act(() => hook.result.current.start());
    await rodar(hook, (h) => h.useToken());
    await post.resolver(resposta(200, fluxo()));
    expect(aberto(hook)).toMatchObject({ mode: "token" });
    expect(aberto(hook).flow?.signin_id).toBe("s1");
  });

  it("ignores a code response after cancel", async () => {
    const hook = await montar();
    await iniciar(hook);
    const post = pendente();
    desviar("POST", `${S1}/code`, post.promessa);
    act(() => hook.result.current.submitCode("a#b"));
    await rodar(hook, (h) => h.cancel());
    await post.resolver(resposta(200, CONECTADO));
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(hook.onConnected).not.toHaveBeenCalled();
  });

  it("ignores a code response after back", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.markOpened());
    const post = pendente();
    desviar("POST", `${S1}/code`, post.promessa);
    act(() => hook.result.current.submitCode("a#b"));
    await rodar(hook, (h) => h.back());
    await post.resolver(resposta(400, INVALIDO));
    expect(aberto(hook)).toMatchObject({ opened: false, error: null, submitting: false });
  });

  it("cancel deletes the sign-in and closes; close does not delete", async () => {
    const hook = await montar();
    await iniciar(hook);
    await rodar(hook, (h) => h.cancel());
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(chamadas("DELETE", S1)).toHaveLength(1);

    await iniciar(hook);
    await rodar(hook, (h) => h.submitCode("a#b"));
    expect(hook.result.current.state.phase).toBe("connected");
    await rodar(hook, (h) => h.close());
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(chamadas("DELETE", S1)).toHaveLength(1);
  });

  it("cancel while the start POST flies deletes the orphan flow", async () => {
    const hook = await montar();
    const post = pendente();
    desviar("POST", INICIO, post.promessa);
    act(() => hook.result.current.start());
    await rodar(hook, (h) => h.cancel());
    await post.resolver(resposta(200, fluxo()));
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(chamadas("DELETE", S1)).toHaveLength(1);
  });

  it("cancels on unmount", async () => {
    const hook = await montar();
    await iniciar(hook);
    hook.unmount();
    await assentar();
    expect(chamadas("DELETE", S1)).toHaveLength(1);
  });

  it("never puts the code or the token in a toast or the console", async () => {
    const espias = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m));
    const hook = await montar();
    await iniciar(hook);
    desviar("POST", `${S1}/code`, resposta(400, INVALIDO), resposta(502));
    await rodar(hook, (h) => h.submitCode("SECRET-CODE#st"));
    await rodar(hook, (h) => h.submitCode("SECRET-CODE#st"));
    await rodar(hook, (h) => h.useToken());
    desviar("POST", TESTE, resposta(200, { ...testeOk, ok: false, auth_error: true }));
    await rodar(hook, (h) => h.submitToken("SECRET-TOKEN"));
    desviar("PUT", CRED, resposta(500));
    await rodar(hook, (h) => h.submitToken("SECRET-TOKEN"));
    expect(screen.queryByText(/SECRET/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/SECRET/);
    expect(JSON.stringify(hook.result.current.state)).not.toMatch(/SECRET/);
    for (const e of espias) expect(JSON.stringify(e.mock.calls)).not.toMatch(/SECRET/);
  });
});
