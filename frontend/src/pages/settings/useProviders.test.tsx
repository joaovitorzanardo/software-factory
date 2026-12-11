import { act, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { provider, providersResponse } from "./fixtures";
import type { ProviderConfig, ProvidersResponse } from "./types";
import { UNREADABLE } from "./texts";
import { PROVIDERS_POLL_MS, useProviders } from "./useProviders";

const LISTA = "/api/providers";
const CONFIG = "/api/providers/config";
const CREDENCIAL = "/api/providers/claude/credential";
const ORIGINAL: ProviderConfig = { primary: "claude", fallback: "codex", failover: true };
const TROCADA: ProviderConfig = { primary: "codex", fallback: "claude", failover: true };

const fetchMock = vi.fn();
// Servidor de mentira: GET devolve a config gravada, PUT aplica o corpo.
let gravada: ProviderConfig;
// Respostas que substituem a do servidor, por rota, uma por chamada.
let desvios: Record<string, Array<Response | Promise<Response>>>;

// Só o que o cliente usa: resolve em microtasks, sem esperar I/O real do corpo.
function resposta(status: number, corpo?: unknown): Response {
  return { status, ok: status >= 200 && status < 300, json: async () => structuredClone(corpo) } as Response;
}

function lista(config: ProviderConfig): ProvidersResponse {
  const papel = (id: "claude" | "codex") =>
    config.primary === id ? "primary" : config.fallback === id ? "fallback" : null;
  return providersResponse({
    config,
    providers: [provider("claude", { role: papel("claude") }), provider("codex", { role: papel("codex") })],
  });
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

const puts = (): ProviderConfig[] => chamadas("PUT", CONFIG).map((i) => JSON.parse(i.body as string));

function Wrapper({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <ToastProvider>{children}</ToastProvider>
    </AuthProvider>
  );
}

// Tempo parado: escoa tudo que já pode resolver, sem deixar toast expirar nem polling disparar.
const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const assentar = () => avancar(0);

async function montar(config: ProviderConfig = ORIGINAL) {
  gravada = config;
  const hook = renderHook(() => useProviders(), { wrapper: Wrapper });
  await assentar();
  expect(hook.result.current.data).not.toBeNull();
  return hook;
}

type Hook = Awaited<ReturnType<typeof montar>>;

async function ocioso(hook: Hook) {
  await assentar();
  expect(hook.result.current.saving).toBe(false);
}

async function achar(mensagem: string) {
  await assentar();
  return screen.getByText(mensagem);
}

async function clicar(mensagem: string, botao: string) {
  const toast = (await achar(mensagem)).parentElement!;
  fireEvent.click(within(toast).getByText(botao));
  await assentar();
}

const toasts = () => [...screen.queryAllByRole("status"), ...screen.queryAllByRole("alert")];

beforeEach(() => {
  vi.useFakeTimers();
  desvios = {};
  fetchMock.mockReset();
  fetchMock.mockImplementation((path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const desvio = desvios[`${method} ${path}`]?.shift();
    if (desvio) return Promise.resolve(desvio);
    if (method === "GET" && path === LISTA) return Promise.resolve(resposta(200, lista(gravada)));
    if (method === "PUT" && path === CONFIG) {
      gravada = JSON.parse(init!.body as string);
      return Promise.resolve(resposta(200, lista(gravada)));
    }
    if (method === "DELETE") return Promise.resolve(resposta(204));
    return Promise.resolve(resposta(404));
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useProviders: config", () => {
  it("swaps and undoes", async () => {
    const hook = await montar();
    act(() => hook.result.current.swapOrder());
    expect(await achar("Fallback order changed")).toBeInTheDocument();
    expect(puts()).toEqual([TROCADA]);
    expect(chamadas("PUT", CONFIG)[0].headers).toMatchObject({ "X-Factory-UI": "1" });
    expect(hook.result.current.data!.config).toEqual(TROCADA);

    await clicar("Fallback order changed", "Undo");
    await assentar();
    expect(puts()).toEqual([TROCADA, ORIGINAL]);
    await ocioso(hook);
    await assentar();
    expect(toasts()).toHaveLength(0);
    expect(hook.result.current.data!.config).toEqual(ORIGINAL);
  });

  it("turns failover off and undoes", async () => {
    const hook = await montar();
    act(() => hook.result.current.setFailover(false));
    await clicar("Failover turned off", "Undo");
    await assentar();
    expect(puts()).toEqual([{ ...ORIGINAL, failover: false }, ORIGINAL]);
    await ocioso(hook);
  });

  it("turns failover on without a fallback", async () => {
    const hook = await montar({ primary: "claude", fallback: null, failover: false });
    act(() => hook.result.current.setFailover(true));
    expect(await achar("Failover turned on")).toBeInTheDocument();
    expect(puts()).toEqual([ORIGINAL]);
    await ocioso(hook);
  });

  it("swaps without a fallback", async () => {
    const hook = await montar({ primary: "claude", fallback: null, failover: false });
    act(() => hook.result.current.swapOrder());
    await achar("Fallback order changed");
    expect(puts()).toEqual([{ primary: "codex", fallback: "claude", failover: false }]);
    await ocioso(hook);
  });

  it("undo of failover keeps a later swap", async () => {
    const hook = await montar();
    act(() => hook.result.current.setFailover(false));
    await achar("Failover turned off");
    act(() => hook.result.current.swapOrder());
    await achar("Fallback order changed");
    await clicar("Failover turned off", "Undo");
    await assentar();
    expect(puts()).toHaveLength(3);
    expect(puts()[2]).toEqual(TROCADA);
    await ocioso(hook);
  });

  it("undo of a swap keeps a later failover change", async () => {
    const hook = await montar();
    act(() => hook.result.current.swapOrder());
    await achar("Fallback order changed");
    act(() => hook.result.current.setFailover(false));
    await achar("Failover turned off");
    await clicar("Fallback order changed", "Undo");
    await assentar();
    expect(puts()).toHaveLength(3);
    expect(puts()[2]).toEqual({ ...ORIGINAL, failover: false });
    await ocioso(hook);
  });

  it("undo of a swap keeps a failover turned on after it", async () => {
    const hook = await montar({ primary: "claude", fallback: null, failover: false });
    act(() => hook.result.current.swapOrder());
    await achar("Fallback order changed");
    act(() => hook.result.current.setFailover(true));
    await achar("Failover turned on");
    await clicar("Fallback order changed", "Undo");
    await assentar();
    expect(puts()).toHaveLength(3);
    expect(puts()[2]).toEqual({ primary: "claude", fallback: "codex", failover: true });
    await ocioso(hook);
  });

  it("is optimistic", async () => {
    const hook = await montar();
    const put = pendente();
    desviar("PUT", CONFIG, put.promessa);
    act(() => hook.result.current.swapOrder());
    await assentar();
    expect(hook.result.current.data!.config).toEqual(TROCADA);
    expect(hook.result.current.data!.providers.map((p) => p.role)).toEqual(["fallback", "primary"]);
    expect(hook.result.current.saving).toBe(true);
    await put.resolver(resposta(200, lista(TROCADA)));
    await ocioso(hook);
  });

  it("rolls back with Retry", async () => {
    const hook = await montar();
    desviar("PUT", CONFIG, resposta(500));
    act(() => hook.result.current.swapOrder());
    await achar("Couldn't save changes");
    await ocioso(hook);
    expect(hook.result.current.data!.config).toEqual(ORIGINAL);
    expect(hook.result.current.data!.providers[0].role).toBe("primary");

    await clicar("Couldn't save changes", "Retry");
    expect(await achar("Fallback order changed")).toBeInTheDocument();
    expect(puts()).toEqual([TROCADA, TROCADA]);
    await ocioso(hook);
  });

  it("a failed Undo offers Retry, with no toast when it works", async () => {
    const hook = await montar();
    act(() => hook.result.current.swapOrder());
    await achar("Fallback order changed");
    desviar("PUT", CONFIG, resposta(500));
    await clicar("Fallback order changed", "Undo");
    await clicar("Couldn't save changes", "Retry");
    await assentar();
    expect(puts()).toEqual([TROCADA, ORIGINAL, ORIGINAL]);
    await ocioso(hook);
    await assentar();
    expect(toasts()).toHaveLength(0);
  });

  it("rolls back silently on 401", async () => {
    const hook = await montar();
    desviar("PUT", CONFIG, resposta(401));
    act(() => hook.result.current.swapOrder());
    await assentar();
    expect(puts()).toHaveLength(1);
    await ocioso(hook);
    await assentar();
    expect(hook.result.current.data!.config).toEqual(ORIGINAL);
    expect(toasts()).toHaveLength(0);
  });

  it("serializes saves", async () => {
    const hook = await montar();
    const put = pendente();
    desviar("PUT", CONFIG, put.promessa);
    act(() => {
      hook.result.current.setFailover(false);
      hook.result.current.swapOrder();
    });
    await assentar();
    expect(puts()).toEqual([{ ...ORIGINAL, failover: false }]);
    // A resposta difere do pedido: o 2º PUT tem de sair dela, não da config otimista.
    await put.resolver(resposta(200, lista(ORIGINAL)));
    await assentar();
    expect(puts()).toHaveLength(2);
    expect(puts()[1]).toEqual(TROCADA);
    await ocioso(hook);
  });

  it("a failed save does not block the queue", async () => {
    const hook = await montar();
    desviar("PUT", CONFIG, Promise.reject(new TypeError("rede")));
    act(() => {
      hook.result.current.setFailover(false);
      hook.result.current.swapOrder();
    });
    await achar("Couldn't save changes");
    await achar("Fallback order changed");
    expect(puts()[1]).toEqual(TROCADA);
    await ocioso(hook);
  });

  it("a failed save after a good one goes back to the good one", async () => {
    const hook = await montar();
    // A recarga fica presa: a tela só tem a resposta do 1º PUT para mostrar.
    desviar("GET", LISTA, pendente().promessa, pendente().promessa);
    desviar("PUT", CONFIG, resposta(200, lista(TROCADA)), resposta(500));
    gravada = TROCADA;
    act(() => {
      hook.result.current.swapOrder();
      hook.result.current.setFailover(false);
    });
    await achar("Couldn't save changes");
    await ocioso(hook);
    expect(hook.result.current.data!.config).toEqual(TROCADA);
  });

  it("keeps the optimistic change when a poll lands mid-save", async () => {
    const hook = await montar();
    const put = pendente();
    desviar("PUT", CONFIG, put.promessa);
    act(() => hook.result.current.swapOrder());
    await assentar();
    expect(hook.result.current.data!.config).toEqual(TROCADA);
    act(() => hook.result.current.reload());
    await assentar();
    expect(chamadas("GET", LISTA)).toHaveLength(2);
    await assentar();
    expect(hook.result.current.data!.config.primary).toBe("codex");
    gravada = TROCADA;
    await put.resolver(resposta(200, lista(TROCADA)));
    await ocioso(hook);
  });

  it("a GET that lands mid-save does not feed the queued change", async () => {
    const hook = await montar();
    const put = pendente();
    desviar("PUT", CONFIG, put.promessa);
    act(() => {
      hook.result.current.setFailover(false);
      hook.result.current.setFailover(false);
    });
    await assentar();
    expect(puts()).toHaveLength(1);
    desviar("GET", LISTA, resposta(200, lista(TROCADA)));
    act(() => hook.result.current.reload());
    await assentar();
    expect(chamadas("GET", LISTA)).toHaveLength(2);
    await assentar();
    await put.resolver(resposta(500));
    await assentar();
    expect(puts()).toHaveLength(2);
    expect(puts()[1]).toEqual({ ...ORIGINAL, failover: false });
    await ocioso(hook);
  });

  it("ignores a stale GET that started before the save and lands after it", async () => {
    const hook = await montar();
    const get = pendente();
    const recarga = pendente();
    // O 1º GET nasce antes da gravação; a recarga pós-gravação fica presa.
    desviar("GET", LISTA, get.promessa, recarga.promessa);
    act(() => hook.result.current.reload());
    await assentar();
    expect(chamadas("GET", LISTA)).toHaveLength(2);
    act(() => hook.result.current.swapOrder());
    await achar("Fallback order changed");
    await get.resolver(resposta(200, lista(ORIGINAL)));
    await assentar();
    expect(hook.result.current.data!.config).toEqual(TROCADA);
    // A próxima mudança parte da config gravada, não do GET velho.
    act(() => hook.result.current.setFailover(false));
    await assentar();
    expect(puts()).toHaveLength(2);
    expect(puts()[1]).toEqual({ ...TROCADA, failover: false });
    await ocioso(hook);
  });

  it("shows fresh data that arrives after the save", async () => {
    const hook = await montar();
    act(() => hook.result.current.swapOrder());
    await ocioso(hook);
    gravada = ORIGINAL; // mudou por fora
    act(() => hook.result.current.reload());
    await assentar();
    expect(hook.result.current.data!.config).toEqual(ORIGINAL);
  });

  it("does nothing before the first load", async () => {
    gravada = ORIGINAL;
    const get = pendente();
    desviar("GET", LISTA, get.promessa);
    const { result } = renderHook(() => useProviders(), { wrapper: Wrapper });
    act(() => {
      result.current.swapOrder();
      result.current.setFailover(false);
    });
    await assentar();
    expect(puts()).toEqual([]);
    expect(result.current.saving).toBe(false);
  });

  it("stays quiet when unmounted mid-save", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const hook = await montar();
    const put = pendente();
    desviar("PUT", CONFIG, put.promessa);
    act(() => hook.result.current.swapOrder());
    await assentar();
    expect(puts()).toHaveLength(1);
    hook.unmount();
    await put.resolver(resposta(500));
    await assentar();
    expect(consoleError).not.toHaveBeenCalled();
    consoleError.mockRestore();
  });

  it("keeps the last data when a load fails and polls on the interval", async () => {
    const hook = await montar();
    desviar("GET", LISTA, resposta(500));
    await avancar(PROVIDERS_POLL_MS);
    await assentar();
    expect(hook.result.current.error).not.toBeNull();
    expect(hook.result.current.data!.config).toEqual(ORIGINAL);
    await avancar(PROVIDERS_POLL_MS);
    await assentar();
    expect(hook.result.current.error).toBeNull();
  });
});

describe("useProviders: undo reads the server", () => {
  let atual: ReturnType<typeof useProviders>;
  function Tela() {
    atual = useProviders();
    return null;
  }

  // O toast fica acima da tela, como no app: sai da tela e o toast continua.
  async function montarTela(config: ProviderConfig = ORIGINAL) {
    gravada = config;
    const pagina = render(<Tela />, { wrapper: Wrapper });
    await assentar();
    expect(atual.data).not.toBeNull();
    return { sair: () => pagina.rerender(<></>) };
  }

  it("an old Undo applies only its field over a newer config, with the screen gone", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const tela = await montarTela();
    act(() => atual.setFailover(false));
    await achar("Failover turned off");
    tela.sair();
    gravada = { primary: "codex", fallback: "claude", failover: false }; // gravado por fora
    await clicar("Failover turned off", "Undo");
    await assentar();
    expect(puts().at(-1)).toEqual({ primary: "codex", fallback: "claude", failover: true });
    expect(toasts()).toHaveLength(0);
    expect(consoleError).not.toHaveBeenCalled();
    consoleError.mockRestore();
  });

  it.each([
    ["failover", (c: ProviderConfig) => ({ ...c, failover: true })],
    ["swap", (c: ProviderConfig) => ({ ...c, primary: "claude" as const, fallback: "codex" as const })],
  ])("refuses when the %s changed since", async (acao, porFora) => {
    const tela = await montarTela();
    const mensagem = acao === "failover" ? "Failover turned off" : "Fallback order changed";
    act(() => (acao === "failover" ? atual.setFailover(false) : atual.swapOrder()));
    await achar(mensagem);
    tela.sair();
    gravada = porFora(gravada);
    await clicar(mensagem, "Undo");
    expect(puts()).toHaveLength(1);
    const toast = (await achar("Couldn't undo: settings changed since.")).parentElement!;
    expect(toast).toHaveAttribute("data-kind", "error");
    expect(within(toast).queryByRole("button")).not.toBeInTheDocument();
  });

  it("a failed read offers Retry, which reads again", async () => {
    await montarTela();
    act(() => atual.setFailover(false));
    await achar("Failover turned off");
    const lidas = chamadas("GET", LISTA).length;
    desviar("GET", LISTA, resposta(500));
    await clicar("Failover turned off", "Undo");
    expect(puts()).toHaveLength(1);
    gravada = { ...gravada, primary: "codex", fallback: "claude" };
    await clicar("Couldn't save changes", "Retry");
    await assentar();
    expect(chamadas("GET", LISTA).length).toBeGreaterThan(lidas + 1);
    expect(puts().at(-1)).toEqual({ primary: "codex", fallback: "claude", failover: true });
  });

  it("a 401 on the read is silent", async () => {
    await montarTela();
    act(() => atual.setFailover(false));
    await achar("Failover turned off");
    desviar("GET", LISTA, resposta(401));
    await clicar("Failover turned off", "Undo");
    await assentar();
    expect(puts()).toHaveLength(1);
    expect(toasts()).toHaveLength(0);
  });
});

describe("useProviders: disconnect", () => {
  const claude = provider("claude");

  it("disconnects", async () => {
    const hook = await montar();
    await act(() => hook.result.current.disconnect(claude));
    expect(chamadas("DELETE", CREDENCIAL)).toHaveLength(1);
    const toast = screen.getByText("Claude Code disconnected").parentElement!;
    expect(toast).toHaveAttribute("data-kind", "saved");
    expect(within(toast).queryByRole("button")).not.toBeInTheDocument();
    await assentar();
    expect(chamadas("GET", LISTA)).toHaveLength(2);
    await assentar();
  });

  it("disconnect failure: 500 offers Retry", async () => {
    const hook = await montar();
    desviar("DELETE", CREDENCIAL, resposta(500));
    await act(() => hook.result.current.disconnect(claude));
    expect(chamadas("GET", LISTA)).toHaveLength(1);
    await clicar("Couldn't disconnect Claude Code", "Retry");
    expect(await achar("Claude Code disconnected")).toBeInTheDocument();
    expect(chamadas("DELETE", CREDENCIAL)).toHaveLength(2);
    await assentar();
  });

  it("disconnect failure: 409 has no Retry", async () => {
    const hook = await montar();
    desviar("DELETE", CREDENCIAL, resposta(409, { error: "env_managed", detail: "x" }));
    await act(() => hook.result.current.disconnect(claude));
    const toast = screen.getByText("Couldn't disconnect Claude Code").parentElement!;
    expect(toast).toHaveAttribute("data-kind", "error");
    expect(within(toast).queryByRole("button")).not.toBeInTheDocument();
  });

  it("disconnect failure: 401 is silent", async () => {
    const hook = await montar();
    desviar("DELETE", CREDENCIAL, resposta(401));
    await act(() => hook.result.current.disconnect(claude));
    expect(toasts()).toHaveLength(0);
  });

  it("never rejects on a network failure", async () => {
    const hook = await montar();
    desviar("DELETE", CREDENCIAL, Promise.reject(new TypeError("rede")));
    await act(async () => {
      await expect(hook.result.current.disconnect(claude)).resolves.toBe(false);
    });
    expect(screen.getByText("Couldn't disconnect Claude Code")).toBeInTheDocument();
  });
});

describe("useProviders: test connection", () => {
  const claude = provider("claude");
  const TESTE = "/api/providers/claude/test";
  const OK = { ok: true, auth_error: false, error_code: null, http_status: 200, tested_at: "2026-12-11T10:00:00Z" };

  it("test ok shows a toast and reloads", async () => {
    const hook = await montar();
    desviar("POST", TESTE, resposta(200, OK));
    await act(() => hook.result.current.testConnection(claude));
    await assentar();
    expect(chamadas("POST", TESTE)).toHaveLength(1);
    expect(screen.getByText("Claude Code connection works").parentElement).toHaveAttribute("data-kind", "saved");
    expect(chamadas("GET", LISTA)).toHaveLength(2);
  });

  it("test not ok reloads without a toast", async () => {
    const hook = await montar();
    desviar("POST", TESTE, resposta(200, { ...OK, ok: false, auth_error: true, http_status: 401 }));
    await act(() => hook.result.current.testConnection(claude));
    await assentar();
    expect(toasts()).toHaveLength(0);
    expect(chamadas("GET", LISTA)).toHaveLength(2);
  });

  it("marks the provider as testing until the answer", async () => {
    const hook = await montar();
    const p = pendente();
    desviar("POST", TESTE, p.promessa);
    let fim!: Promise<void>;
    act(() => {
      fim = hook.result.current.testConnection(claude);
    });
    expect(hook.result.current.testing.has("claude")).toBe(true);
    // Segunda chamada em voo é ignorada.
    await act(() => hook.result.current.testConnection(claude));
    expect(chamadas("POST", TESTE)).toHaveLength(1);
    await p.resolver(resposta(200, OK));
    await act(() => fim);
    expect(hook.result.current.testing.has("claude")).toBe(false);
  });

  it("keeps testing while a poll lands", async () => {
    const hook = await montar();
    const p = pendente();
    desviar("POST", TESTE, p.promessa);
    act(() => void hook.result.current.testConnection(claude));
    await avancar(PROVIDERS_POLL_MS);
    expect(chamadas("GET", LISTA).length).toBeGreaterThan(1);
    expect(hook.result.current.testing.has("claude")).toBe(true);
    await p.resolver(resposta(200, OK));
    await assentar();
    expect(hook.result.current.testing.has("claude")).toBe(false);
  });

  it("409 no_credential", async () => {
    const hook = await montar();
    desviar("POST", TESTE, resposta(409, { error: "no_credential", detail: "x" }));
    await act(() => hook.result.current.testConnection(claude));
    const toast = screen.getByText("Connect Claude Code before testing.").parentElement!;
    expect(toast).toHaveAttribute("data-kind", "error");
    expect(within(toast).queryByRole("button")).not.toBeInTheDocument();
    expect(hook.result.current.testing.has("claude")).toBe(false);
  });

  it.each(["master_key_missing", "undecryptable"])("409 %s shows the unreadable text", async (code) => {
    const hook = await montar();
    desviar("POST", TESTE, resposta(409, { error: code, detail: "x" }));
    await act(() => hook.result.current.testConnection(claude));
    expect(screen.getByText(UNREADABLE)).toBeInTheDocument();
  });

  it("network error offers Retry", async () => {
    const hook = await montar();
    desviar("POST", TESTE, Promise.reject(new TypeError("rede")));
    await act(() => hook.result.current.testConnection(claude));
    await clicar("Couldn't test Claude Code", "Retry");
    expect(chamadas("POST", TESTE)).toHaveLength(2);
  });

  it("401 is silent", async () => {
    const hook = await montar();
    desviar("POST", TESTE, resposta(401));
    await act(() => hook.result.current.testConnection(claude));
    expect(toasts()).toHaveLength(0);
    expect(hook.result.current.testing.has("claude")).toBe(false);
  });
});

describe("useProviders: save API key", () => {
  const claude = provider("claude");
  const TESTE = "/api/providers/claude/test";
  const CHAVE = "sk-test-123456789";
  const OK = { ok: true, auth_error: false, error_code: null, http_status: 200, tested_at: "2026-12-11T10:00:00Z" };
  const semChave = () => {
    for (const t of toasts()) expect(t.textContent).not.toContain(CHAVE);
    for (const [path] of fetchMock.mock.calls) expect(path).not.toContain(CHAVE);
  };

  it("saves the key, then tests", async () => {
    const hook = await montar();
    desviar("PUT", CREDENCIAL, resposta(200, provider("claude", { auth_method: "api_key", mask: "••••a9F3" })));
    desviar("POST", TESTE, resposta(200, OK));
    let r: unknown;
    await act(async () => {
      r = await hook.result.current.saveApiKey(claude, CHAVE);
    });
    await assentar();
    expect(r).toBeNull();
    const [put] = chamadas("PUT", CREDENCIAL);
    expect(JSON.parse(put.body as string)).toEqual({ kind: "api_key", value: CHAVE });
    expect(screen.getByText("API key saved")).toBeInTheDocument();
    expect(chamadas("POST", TESTE)).toHaveLength(1);
    semChave();
  });

  it("reloads right after the PUT, before the test answers", async () => {
    const hook = await montar();
    const antes = chamadas("GET", LISTA).length;
    const teste = pendente();
    desviar("PUT", CREDENCIAL, resposta(200, provider("claude", { auth_method: "api_key", mask: "••••a9F3" })));
    desviar("POST", TESTE, teste.promessa);
    await act(async () => void (await hook.result.current.saveApiKey(claude, CHAVE)));
    await assentar();
    expect(chamadas("POST", TESTE)).toHaveLength(1);
    expect(chamadas("GET", LISTA).length).toBeGreaterThan(antes);
    await teste.resolver(resposta(200, OK));
    await assentar();
  });

  it.each([
    [422, "invalid"],
    [409, "env_managed"],
    [503, "no_master_key"],
    [500, "failed"],
  ])("save error %s", async (status, esperado) => {
    const hook = await montar();
    desviar("PUT", CREDENCIAL, resposta(status, { error: "x", detail: "y" }));
    let r: unknown;
    await act(async () => {
      r = await hook.result.current.saveApiKey(claude, CHAVE);
    });
    expect(r).toBe(esperado);
    expect(chamadas("POST", TESTE)).toHaveLength(0);
    expect(toasts()).toHaveLength(0);
    semChave();
  });

  it("401 returns failed without a toast", async () => {
    const hook = await montar();
    desviar("PUT", CREDENCIAL, resposta(401));
    let r: unknown;
    await act(async () => {
      r = await hook.result.current.saveApiKey(claude, CHAVE);
    });
    expect(r).toBe("failed");
    expect(toasts()).toHaveLength(0);
  });

  it("never puts the typed key in a toast when the test fails", async () => {
    const hook = await montar();
    desviar("PUT", CREDENCIAL, resposta(200, lista(ORIGINAL)));
    desviar("POST", TESTE, Promise.reject(new TypeError("rede")));
    await act(async () => void (await hook.result.current.saveApiKey(claude, CHAVE)));
    await assentar();
    expect(screen.getByText("Couldn't test Claude Code")).toBeInTheDocument();
    semChave();
  });
});
