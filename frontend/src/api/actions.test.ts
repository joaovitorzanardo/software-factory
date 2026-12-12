import { ApiError } from "./client";
import { postAnswer, postApproveMerge, postStop } from "./actions";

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
});

describe("ações pela UI", () => {
  it("postAnswer manda o texto e devolve o JSON", async () => {
    fetchMock.mockResolvedValue(resposta(200, { status: "posted", comment_id: "c1" }));
    const r = await postAnswer("COM-89", "30s");
    expect(r).toEqual({ status: "posted", comment_id: "c1" });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/executions/COM-89/answer");
    expect(init.method).toBe("POST");
    expect(init.body).toBe('{"text":"30s"}');
    expect(init.headers["X-Factory-UI"]).toBe("1");
  });

  it("postStop escapa a ref e não manda corpo", async () => {
    fetchMock.mockResolvedValue(resposta(200, { status: "paused" }));
    await postStop("COM 89");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/executions/COM%2089/stop");
    expect(init.body).toBeUndefined();
  });

  it("postApproveMerge manda o sha completo", async () => {
    fetchMock.mockResolvedValue(resposta(200, { status: "posted", comment_id: "c2", sha: "a1b2c3d4e5" }));
    await postApproveMerge("COM-89", "a1b2c3d4e5");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/executions/COM-89/approve-merge");
    expect(init.body).toBe('{"sha":"a1b2c3d4e5"}');
  });

  it("409 rejeita com ApiError", async () => {
    fetchMock.mockResolvedValue(resposta(409, { error: "stale" }));
    await expect(postStop("COM-89")).rejects.toMatchObject({ status: 409 });
    fetchMock.mockResolvedValue(resposta(409, { error: "stale" }));
    await expect(postStop("COM-89")).rejects.toBeInstanceOf(ApiError);
  });
});
