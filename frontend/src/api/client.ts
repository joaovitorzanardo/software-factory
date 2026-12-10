// Cliente fino sobre fetch: cookie de sessão same-origin, nunca token no bundle.

export class UnauthorizedError extends Error {
  constructor() {
    super("Unauthorized");
    this.name = "UnauthorizedError";
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number) {
    super(`API error ${status}`);
    this.name = "ApiError";
    this.status = status;
  }
}

// Singleton definido pelo AuthProvider; avisa a UI que o cookie não vale mais.
let onUnauthorized: () => void = () => {};

export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

function checar(res: Response): void {
  if (res.status === 401) {
    onUnauthorized();
    throw new UnauthorizedError();
  }
  if (!res.ok) throw new ApiError(res.status);
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    signal,
  });
  checar(res);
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
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  checar(res);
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
    if (res.status === 204) return "ok";
    if (res.status === 401) return "invalid";
    return "error";
  } catch {
    return "error";
  }
}
