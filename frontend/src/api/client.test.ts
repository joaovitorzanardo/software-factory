import { ApiError, UnauthorizedError, apiGet, apiSend, setUnauthorizedHandler, signIn } from "./client";

const fetchMock = vi.fn();

function resposta(status: number, corpo?: unknown): Response {
  return new Response(corpo === undefined ? null : JSON.stringify(corpo), { status });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  setUnauthorizedHandler(() => {});
});

describe("apiGet", () => {
  it("apiGet sends same-origin credentials and parses JSON", async () => {
    fetchMock.mockResolvedValue(resposta(200, { needs_you_count: 2 }));
    const controller = new AbortController();
    const data = await apiGet<{ needs_you_count: number }>("/api/header", controller.signal);
    expect(data).toEqual({ needs_you_count: 2 });
    expect(fetchMock).toHaveBeenCalledWith("/api/header", {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
  });

  it("apiGet throws UnauthorizedError and calls the handler on 401", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(resposta(401));
    await expect(apiGet("/api/header")).rejects.toBeInstanceOf(UnauthorizedError);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("apiGet throws ApiError with status on 500", async () => {
    fetchMock.mockResolvedValue(resposta(500));
    const erro = await apiGet("/api/header").catch((e: unknown) => e);
    expect(erro).toBeInstanceOf(ApiError);
    expect((erro as ApiError).status).toBe(500);
  });
});

describe("401 atrasado", () => {
  it("does not call the handler when the request was aborted", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    const controller = new AbortController();
    fetchMock.mockImplementation(async () => {
      controller.abort();
      return resposta(401);
    });
    await expect(apiGet("/api/header", controller.signal)).rejects.toBeInstanceOf(UnauthorizedError);
    expect(handler).not.toHaveBeenCalled();
  });

  it("does not call the handler for a 401 from a request started before sign-in", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    let resolver: (r: Response) => void = () => {};
    fetchMock.mockImplementationOnce(() => new Promise<Response>((r) => (resolver = r)));
    const pendente = apiGet("/api/header").catch((e: unknown) => e);
    fetchMock.mockResolvedValueOnce(resposta(204));
    expect(await signIn("abc")).toBe("ok");
    resolver(resposta(401));
    expect(await pendente).toBeInstanceOf(UnauthorizedError);
    expect(handler).not.toHaveBeenCalled();
  });
});

describe("apiSend", () => {
  it("apiSend adds X-Factory-UI: 1 and JSON body", async () => {
    fetchMock.mockResolvedValue(resposta(204));
    const out = await apiSend<unknown>("POST", "/api/x", { a: 1 });
    expect(out).toBeNull();
    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/x");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers).toMatchObject({ "X-Factory-UI": "1", "Content-Type": "application/json" });
    expect(init.body).toBe(JSON.stringify({ a: 1 }));
  });

  it("apiSend parses JSON when the response has a body", async () => {
    fetchMock.mockResolvedValue(resposta(200, { ok: true }));
    expect(await apiSend("PUT", "/api/x")).toEqual({ ok: true });
  });
});

describe("signIn", () => {
  it("signIn posts the token to /api/session", async () => {
    fetchMock.mockResolvedValue(resposta(204));
    expect(await signIn("abc")).toBe("ok");
    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/session");
    expect(init.method).toBe("POST");
    expect(init.body).toBe('{"token":"abc"}');
    expect(init.headers).toMatchObject({ "X-Factory-UI": "1" });
  });

  it("signIn maps 401 to invalid without calling the unauthorized handler", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(resposta(401));
    expect(await signIn("ruim")).toBe("invalid");
    expect(handler).not.toHaveBeenCalled();
  });

  it("signIn maps other statuses and network failures to error", async () => {
    fetchMock.mockResolvedValueOnce(resposta(500));
    expect(await signIn("x")).toBe("error");
    fetchMock.mockRejectedValueOnce(new TypeError("rede"));
    expect(await signIn("x")).toBe("error");
  });
});

describe("ApiError body", () => {
  async function erroDe(res: Response, chamar = () => apiGet("/api/x")): Promise<ApiError> {
    fetchMock.mockResolvedValue(res);
    return (await chamar().catch((e: unknown) => e)) as ApiError;
  }

  const formatos: Array<[string, number, unknown, string | null, unknown]> = [
    ["providers", 409, { detail: "vem do ambiente", error: "env_managed" }, "env_managed", "vem do ambiente"],
    [
      "invalid code", 400,
      { detail: { state: "pending", error: "invalid_code", message: "m" }, error: "invalid_code" },
      "invalid_code", { state: "pending", error: "invalid_code", message: "m" },
    ],
    ["actions", 409, { detail: "a issue não está aguardando resposta" }, null, "a issue não está aguardando resposta"],
    [
      "FastAPI validation", 422,
      { detail: [{ type: "int_parsing", loc: ["query", "page"], msg: "m", input: "abc" }] },
      null, [{ type: "int_parsing", loc: ["query", "page"], msg: "m", input: "abc" }],
    ],
    ["non-string error", 500, { error: 7 }, null, null],
    ["JSON null", 500, null, null, null],
    ["JSON string", 500, "falhou", null, null],
    ["JSON list", 500, ["falhou"], null, null],
  ];

  it.each(formatos)("%s", async (_nome, status, corpo, code, detail) => {
    const erro = await erroDe(resposta(status, corpo));
    expect(erro).toBeInstanceOf(ApiError);
    expect(erro).toMatchObject({ status, code });
    expect(erro.detail).toEqual(detail);
    expect(erro.message).toBe(`API error ${status}`);
  });

  it("no body", async () => {
    expect(await erroDe(resposta(503))).toMatchObject({ status: 503, code: null, detail: null });
  });

  it("HTML body", async () => {
    const erro = await erroDe(new Response("<h1>Bad gateway</h1>", { status: 502 }));
    expect(erro).toBeInstanceOf(ApiError);
    expect(erro).toMatchObject({ status: 502, code: null, detail: null });
  });

  it("apiSend exposes the code too", async () => {
    const res = resposta(404, { detail: "sign-in desconhecido ou expirado", error: "signin_not_found" });
    const erro = await erroDe(res, () => apiSend("DELETE", "/api/x"));
    expect(erro).toMatchObject({ status: 404, code: "signin_not_found", detail: "sign-in desconhecido ou expirado" });
  });

  it("401 does not wait for the body", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    // Stream que nunca fecha: ler o corpo travaria o teste.
    fetchMock.mockResolvedValue(new Response(new ReadableStream(), { status: 401 }));
    await expect(apiGet("/api/x")).rejects.toBeInstanceOf(UnauthorizedError);
    expect(handler).toHaveBeenCalledTimes(1);
  });
});
