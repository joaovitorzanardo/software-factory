import { act, fireEvent, renderHook, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { AuthProvider } from "../../auth/AuthContext";
import { ToastProvider } from "../../components/Toast";
import { provider } from "./fixtures";
import type { DeviceCodeStart } from "./signin";
import { useCodexSignIn } from "./useCodexSignIn";

const INICIO = "/api/providers/codex/signin";
const S1 = `${INICIO}/s1`;
const S2 = `${INICIO}/s2`;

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

const codigo = (id = "s1"): DeviceCodeStart => ({
  signin_id: id,
  method: "device_code",
  url: "https://auth.openai.com/codex/device",
  user_code: "ABCD-1234",
  interval: 5,
  expires_at: new Date(Date.now() + 15 * 60_000).toISOString(),
});

const PENDING = { state: "pending", message: null, error: null };

function Wrapper({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <ToastProvider>{children}</ToastProvider>
    </AuthProvider>
  );
}

const avancar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const assentar = () => avancar(0);

async function montar() {
  const onConnected = vi.fn();
  const hook = renderHook(() => useCodexSignIn(onConnected), { wrapper: Wrapper });
  await assentar();
  return { ...hook, onConnected };
}

type Hook = Awaited<ReturnType<typeof montar>>;

async function iniciar(hook: Hook) {
  act(() => hook.result.current.start());
  await assentar();
}

const toasts = () => [...screen.queryAllByRole("status"), ...screen.queryAllByRole("alert")];

async function clicar(mensagem: string, botao: string) {
  const toast = screen.getByText(mensagem).parentElement!;
  fireEvent.click(within(toast).getByText(botao));
  await assentar();
}

beforeEach(() => {
  vi.useFakeTimers();
  desvios = {};
  fetchMock.mockReset();
  fetchMock.mockImplementation((path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const desvio = desvios[`${method} ${path}`]?.shift();
    if (desvio) return Promise.resolve(desvio);
    if (method === "POST" && path === INICIO) return Promise.resolve(resposta(200, codigo()));
    if (method === "GET" && path === S1) return Promise.resolve(resposta(200, PENDING));
    if (method === "DELETE") return Promise.resolve(resposta(204));
    return Promise.resolve(resposta(404));
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useCodexSignIn", () => {
  it("starts and moves to waiting", async () => {
    const hook = await montar();
    const post = pendente();
    desviar("POST", INICIO, post.promessa);
    act(() => hook.result.current.start());
    expect(hook.result.current.state).toEqual({ phase: "starting" });
    const c = codigo();
    await post.resolver(resposta(200, c));
    expect(hook.result.current.state).toEqual({ phase: "waiting", code: c, opened: false });
    expect(chamadas("POST", INICIO)[0].headers).toMatchObject({ "X-Factory-UI": "1" });
  });

  it("respects the interval and never overlaps", async () => {
    const hook = await montar();
    await iniciar(hook);
    await avancar(4999);
    expect(chamadas("GET", S1)).toHaveLength(0);
    const get = pendente();
    desviar("GET", S1, get.promessa);
    await avancar(1);
    expect(chamadas("GET", S1)).toHaveLength(1);
    await avancar(20_000);
    expect(chamadas("GET", S1)).toHaveLength(1);
    await get.resolver(resposta(200, PENDING));
    await avancar(4999);
    expect(chamadas("GET", S1)).toHaveLength(1);
    await avancar(1);
    expect(chamadas("GET", S1)).toHaveLength(2);
  });

  it("keeps waiting on pending with a provider_unavailable error", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(200, { state: "pending", message: null, error: "provider_unavailable" }));
    await avancar(5000);
    expect(hook.result.current.state.phase).toBe("waiting");
    await avancar(5000);
    expect(chamadas("GET", S1)).toHaveLength(2);
  });

  it("connects once and stops polling", async () => {
    const hook = await montar();
    await iniciar(hook);
    const codex = provider("codex");
    desviar("GET", S1, resposta(200, { state: "connected", message: null, error: null, provider: codex }));
    await avancar(5000);
    expect(hook.result.current.state).toEqual({ phase: "connected", provider: codex });
    expect(hook.onConnected).toHaveBeenCalledTimes(1);
    await avancar(60_000);
    expect(chamadas("GET", S1)).toHaveLength(1);
    expect(hook.onConnected).toHaveBeenCalledTimes(1);
  });

  it.each(["expired", "denied", "failed"] as const)("moves to %s and stops polling", async (estado) => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(200, { state: estado, message: null, error: null }));
    await avancar(5000);
    expect(hook.result.current.state).toMatchObject({ phase: estado, code: { signin_id: "s1" }, opened: false });
    await avancar(60_000);
    expect(chamadas("GET", S1)).toHaveLength(1);
  });

  it("a 404 on the status means lost", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(404));
    await avancar(5000);
    expect(hook.result.current.state.phase).toBe("lost");
    await avancar(60_000);
    expect(chamadas("GET", S1)).toHaveLength(1);
  });

  it("expires when the countdown hits zero, with no new GET", async () => {
    const hook = await montar();
    await iniciar(hook);
    await avancar(15 * 60_000 + 1000);
    expect(hook.result.current.state.phase).toBe("expired");
    const antes = chamadas("GET", S1).length;
    await avancar(60_000);
    expect(chamadas("GET", S1)).toHaveLength(antes);
  });

  it("a 502 on the status stops and offers Retry, which polls at once", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(502));
    await avancar(5000);
    expect(hook.result.current.state.phase).toBe("waiting");
    expect(screen.getByText("Couldn't check sign-in status")).toBeInTheDocument();
    await avancar(3000);
    expect(chamadas("GET", S1)).toHaveLength(1);
    expect(toasts()).toHaveLength(1);
    await clicar("Couldn't check sign-in status", "Retry");
    expect(chamadas("GET", S1)).toHaveLength(2);
    await avancar(5000);
    expect(chamadas("GET", S1)).toHaveLength(3);
  });

  it("a network failure on the status behaves like a 502", async () => {
    const hook = await montar();
    await iniciar(hook);
    let falhar!: (e: unknown) => void;
    desviar("GET", S1, new Promise<Response>((_, rej) => (falhar = rej)));
    await avancar(5000);
    await act(async () => falhar(new TypeError("rede")));
    expect(screen.getByText("Couldn't check sign-in status")).toBeInTheDocument();
    expect(hook.result.current.state.phase).toBe("waiting");
  });

  it("a 401 on the status is silent", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(401));
    await avancar(5000);
    expect(toasts()).toHaveLength(0);
    await avancar(30_000);
    expect(chamadas("GET", S1)).toHaveLength(1);
  });

  it("a 502 on start closes and offers Retry", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(502));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    await clicar("Couldn't start sign-in", "Retry");
    expect(chamadas("POST", INICIO)).toHaveLength(2);
    expect(hook.result.current.state.phase).toBe("waiting");
  });

  it("a 409 on start explains the env var, with no button", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(409, { error: "env_managed" }));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    const toast = screen.getByText("Codex is set by an environment variable.").parentElement!;
    expect(toast).toHaveAttribute("data-kind", "error");
    expect(within(toast).queryByRole("button")).not.toBeInTheDocument();
  });

  it("a 503 on start explains the missing key, with no button", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(503, { error: "x" }));
    await iniciar(hook);
    const toast = screen.getByText("Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server.")
      .parentElement!;
    expect(within(toast).queryByRole("button")).not.toBeInTheDocument();
  });

  it("a 401 on start closes silently", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(401));
    await iniciar(hook);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(toasts()).toHaveLength(0);
  });

  it("sends one POST at a time", async () => {
    const hook = await montar();
    const post = pendente();
    desviar("POST", INICIO, post.promessa);
    act(() => {
      hook.result.current.start();
      hook.result.current.start();
    });
    await assentar();
    expect(chamadas("POST", INICIO)).toHaveLength(1);
    await post.resolver(resposta(200, codigo()));
  });

  it("cancel deletes the sign-in and closes; a 404 DELETE is silent", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("DELETE", S1, resposta(404));
    act(() => hook.result.current.cancel());
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    await assentar();
    expect(chamadas("DELETE", S1)).toHaveLength(1);
    expect(toasts()).toHaveLength(0);
  });

  it("stops polling after cancel", async () => {
    const hook = await montar();
    await iniciar(hook);
    act(() => hook.result.current.cancel());
    await assentar();
    const antes = fetchMock.mock.calls.length;
    await avancar(60_000);
    expect(fetchMock.mock.calls).toHaveLength(antes);
  });

  it("close closes without DELETE", async () => {
    const hook = await montar();
    await iniciar(hook);
    act(() => hook.result.current.close());
    await avancar(60_000);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
    expect(chamadas("DELETE", S1)).toHaveLength(0);
    expect(chamadas("GET", S1)).toHaveLength(0);
  });

  it("ignores a response from an old flow", async () => {
    const hook = await montar();
    await iniciar(hook);
    const get = pendente();
    desviar("GET", S1, get.promessa);
    await avancar(5000);
    const c2 = codigo("s2");
    desviar("POST", INICIO, resposta(200, c2));
    await iniciar(hook);
    expect(hook.result.current.state).toMatchObject({ phase: "waiting", code: { signin_id: "s2" } });
    await get.resolver(resposta(200, { state: "denied", message: null, error: null }));
    expect(hook.result.current.state).toMatchObject({ phase: "waiting", code: { signin_id: "s2" } });
    expect(chamadas("GET", S2)).toHaveLength(0);
    await avancar(5000);
    expect(chamadas("GET", S2)).toHaveLength(1);
  });

  it("cancels on unmount", async () => {
    const hook = await montar();
    await iniciar(hook);
    hook.unmount();
    await assentar();
    expect(chamadas("DELETE", S1)).toHaveLength(1);
    await avancar(60_000);
    expect(chamadas("GET", S1)).toHaveLength(0);
  });

  it("markOpened sticks, including after expiring", async () => {
    const hook = await montar();
    await iniciar(hook);
    act(() => hook.result.current.markOpened());
    expect(hook.result.current.state).toMatchObject({ phase: "waiting", opened: true });
    desviar("GET", S1, resposta(200, { state: "expired", message: null, error: null }));
    await avancar(5000);
    expect(hook.result.current.state).toMatchObject({ phase: "expired", opened: true });
  });

  it("start after cancel during starting is not blocked; the stale POST is deleted", async () => {
    const hook = await montar();
    const post1 = pendente();
    desviar("POST", INICIO, post1.promessa);
    act(() => hook.result.current.start());
    act(() => hook.result.current.cancel());
    const c2 = codigo("s2");
    desviar("POST", INICIO, resposta(200, c2));
    await iniciar(hook);
    expect(chamadas("POST", INICIO)).toHaveLength(2);
    expect(hook.result.current.state).toMatchObject({ phase: "waiting", code: { signin_id: "s2" } });
    await post1.resolver(resposta(200, codigo("s1")));
    expect(chamadas("DELETE", S1)).toHaveLength(1);
    expect(hook.result.current.state).toMatchObject({ phase: "waiting", code: { signin_id: "s2" } });
  });

  it("the status error toast stays until Retry", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(502));
    await avancar(5000);
    await avancar(10 * 60_000 - 5000);
    expect(screen.getByText("Couldn't check sign-in status")).toBeInTheDocument();
  });

  it("floors the interval at 1 s", async () => {
    const hook = await montar();
    desviar("POST", INICIO, resposta(200, { ...codigo(), interval: 0.2 }));
    await iniciar(hook);
    await avancar(999);
    expect(chamadas("GET", S1)).toHaveLength(0);
    await avancar(1);
    expect(chamadas("GET", S1)).toHaveLength(1);
  });

  it("cancel in a terminal state deletes the sign-in; close does not", async () => {
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(200, { state: "expired", message: null, error: null }));
    await avancar(5000);
    expect(hook.result.current.state.phase).toBe("expired");
    await avancar(60_000);
    expect(chamadas("GET", S1)).toHaveLength(1);
    act(() => hook.result.current.cancel());
    await assentar();
    expect(chamadas("DELETE", S1)).toHaveLength(1);
    expect(hook.result.current.state).toEqual({ phase: "closed" });
  });

  it("markOpened applies in denied, failed and lost", async () => {
    for (const estado of ["denied", "failed"] as const) {
      fetchMock.mockClear();
      const hook = await montar();
      await iniciar(hook);
      desviar("GET", S1, resposta(200, { state: estado, message: null, error: null }));
      await avancar(5000);
      act(() => hook.result.current.markOpened());
      expect(hook.result.current.state).toMatchObject({ phase: estado, opened: true });
      hook.unmount();
    }
    const hook = await montar();
    await iniciar(hook);
    desviar("GET", S1, resposta(404));
    await avancar(5000);
    act(() => hook.result.current.markOpened());
    expect(hook.result.current.state).toMatchObject({ phase: "lost", opened: true });
  });
});
