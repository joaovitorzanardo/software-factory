// Cliente fino sobre fetch: cookie de sessão same-origin, nunca token no bundle.

export class UnauthorizedError extends Error {
  constructor() {
    super("Unauthorized");
    this.name = "UnauthorizedError";
  }
}

export class ApiError extends Error {
  status: number;
  // `code` vem do campo `error` do corpo; `detail` é texto, objeto ou lista, conforme a rota.
  // Nenhum dos dois entra em `message`.
  code: string | null;
  detail: unknown;
  constructor(status: number, code: string | null = null, detail: unknown = null) {
    super(`API error ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

// Singleton definido pelo AuthProvider; avisa a UI que o cookie não vale mais.
let onUnauthorized: () => void = () => {};

export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

// Sobe a cada login bem-sucedido. Um 401 de requisição iniciada antes do login é velho e não vale.
let sessionEpoch = 0;

// Corpo que não é JSON de objeto (HTML, texto, lista, null) não traz código nem detalhe.
async function lerErro(res: Response): Promise<{ code: string | null; detail: unknown }> {
  let corpo: unknown = null;
  try {
    corpo = await res.json();
  } catch {
    corpo = null;
  }
  if (typeof corpo !== "object" || corpo === null || Array.isArray(corpo)) {
    return { code: null, detail: null };
  }
  const { error, detail } = corpo as { error?: unknown; detail?: unknown };
  return { code: typeof error === "string" ? error : null, detail: detail ?? null };
}

async function checar(res: Response, epochInicial: number, signal?: AbortSignal): Promise<void> {
  // O 401 sai antes de qualquer await: não espera o corpo de uma sessão que já expirou.
  if (res.status === 401) {
    if (!signal?.aborted && epochInicial === sessionEpoch) onUnauthorized();
    throw new UnauthorizedError();
  }
  if (!res.ok) {
    const { code, detail } = await lerErro(res);
    throw new ApiError(res.status, code, detail);
  }
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const epoch = sessionEpoch;
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    signal,
  });
  await checar(res, epoch, signal);
  return (await res.json()) as T;
}

export async function apiSend<T>(
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T | null> {
  // O backend exige X-Factory-UI nas ações por cookie.
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
    "X-Factory-UI": "1",
  };
  const epoch = sessionEpoch;
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  await checar(res, epoch);
  if (res.status === 204) return null;
  return (await res.json()) as T;
}

// Não usa `checar`: um 401 aqui é token errado, não sessão expirada.
export async function signIn(token: string): Promise<"ok" | "invalid" | "error"> {
  try {
    const res = await fetch("/api/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Factory-UI": "1" },
      body: JSON.stringify({ token }),
    });
    if (res.status === 204) {
      sessionEpoch += 1;
      return "ok";
    }
    if (res.status === 401) return "invalid";
    return "error";
  } catch {
    return "error";
  }
}
