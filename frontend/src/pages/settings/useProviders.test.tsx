import { act, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { provider, providersResponse } from "./fixtures";
import type { ProviderConfig, ProvidersResponse } from "./types";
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
      await expect(hook.result.current.disconnect(claude)).resolves.toBeUndefined();
    });
    expect(screen.getByText("Couldn't disconnect Claude Code")).toBeInTheDocument();
  });
});
