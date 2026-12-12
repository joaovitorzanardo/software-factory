import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import type { IssueExpandedData } from "../../api/types";
import { ToastProvider } from "../../components/Toast";
import { AuthProvider, useAuth } from "../../auth/AuthContext";
import { SHELL_POLL_MS } from "../../shell/useShellData";
import { OverviewPage } from "./OverviewPage";
import type { NeedsYouItem, OverviewResponse } from "./types";

const fetchMock = vi.fn();
const resposta = (status: number, corpo?: unknown) =>
  new Response(corpo === undefined ? null : JSON.stringify(corpo), { status });

const item: NeedsYouItem = {
  identifier: "COM-89", issue_id: "u1", comment_id: "c1", title: "Fix checkout timeout", stage: "implement",
  waiting_since: "2026-12-08T12:00:00Z", text: "Mock or fix?", reason_text: "The analysis needs a decision",
  expires_at: "2026-12-15T12:00:00Z", expires_soon: true, merge_approval: false, answerable: true,
  reason: null, created_at: null, files: [], sha: null, sha_short: null,
};
const issue = {
  identifier: "ATL-157", title: "Bulk invite members from CSV", url: null, stage: "implement", state: "running",
  attempt: 1, attempt_limit: 3, tokens: { total: 1200, cost_usd: 1.5 }, updated_at: "2026-12-11T09:00:00Z", steps: [],
} as unknown as IssueExpandedData;
const OVERVIEW: OverviewResponse = {
  needs_you: [item],
  cards: {
    active_issues: { current: 12, previous: 9 },
    merges: { current: 18, previous: 14 },
    cost: { current: { cost_usd: 412.8 }, previous: { cost_usd: 440 } },
  },
  active: [issue],
  temporal_available: true,
};
const HEALTH = {
  temporal: "ok",
  linear_webhook: { last_received_at: "2026-12-11T10:00:00Z", recent: true },
  workspace: { projects: 1, new: false },
};
const DOWN_OVERVIEW: OverviewResponse = {
  ...OVERVIEW,
  needs_you: [{ ...item, answerable: false }],
  cards: { ...OVERVIEW.cards, active_issues: { current: null, previous: null } },
  active: [],
  temporal_available: false,
};
const DOWN_HEALTH = { ...HEALTH, temporal: "unreachable" };

let overview: () => Response | Promise<Response>;
let post: () => Response | Promise<Response>;
let health: () => Response | Promise<Response>;

function Sonda() {
  const l = useLocation();
  return (
    <>
      <div data-testid="sonda">{l.pathname + l.search}</div>
      <div data-testid="sonda-state">{JSON.stringify(l.state)}</div>
    </>
  );
}
function montar() {
  return render(
    <AuthProvider>
      <ToastProvider>
        <MemoryRouter initialEntries={["/"]}>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/executions" element={<Sonda />} />
            <Route path="/executions/:ref" element={<Sonda />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </AuthProvider>,
  );
}
const NOVO = { ...HEALTH, workspace: { projects: 0, new: true } };
const SEM_WEBHOOK = { ...HEALTH, linear_webhook: { last_received_at: null, recent: false } };

beforeEach(() => {
  fetchMock.mockReset();
  overview = () => resposta(200, OVERVIEW);
  health = () => resposta(200, HEALTH);
  post = () => resposta(200, { status: "posted", comment_id: "x", sha: "s" });
  fetchMock.mockImplementation((path: string, init?: RequestInit) =>
    Promise.resolve(
      init?.method === "POST" ? post() : path === "/api/overview" ? overview() : path === "/api/health" ? health() : resposta(404),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const chamadas = (p: string) => fetchMock.mock.calls.filter((c) => c[0] === p).length;

describe("OverviewPage", () => {
  it("shows the three sections", async () => {
    montar();
    expect(await screen.findByText("Needs you")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View all 1 →" })).toHaveAttribute("href", "/executions?state=waiting");
    for (const t of ["12", "↑ 3 vs last week", "18", "↑ 4 vs last week", "$412.80", "↓ 6% vs last week", "1 issue", "ATL-157"]) {
      expect(screen.getByText(t)).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "View all issues →" })).toHaveAttribute("href", "/executions");
    expect(screen.queryByText(/Illustrative data/)).toBeNull();
    expect(screen.getAllByText("Active issues")).toHaveLength(2);
    expect(screen.getByText("Merged this week")).toBeInTheDocument();
    expect(screen.getByText("Est. cost (7d)")).toBeInTheDocument();
  });
  it("question near timeout is urgent", async () => {
    montar();
    expect(await screen.findByTestId("question-card")).toHaveAttribute("data-urgent", "true");
  });
  it("hides Needs you when empty", async () => {
    overview = () => resposta(200, { ...OVERVIEW, needs_you: [] });
    montar();
    expect(await screen.findByText("ATL-157")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Needs you" })).toBeNull();
    expect(screen.getByText("$412.80")).toBeInTheDocument();
  });
  it("no active issues", async () => {
    overview = () => resposta(200, { ...OVERVIEW, active: [] });
    montar();
    expect(await screen.findByText("0 issues")).toBeInTheDocument();
    expect(screen.getByText("No active issues")).toBeInTheDocument();
  });
  it("opens the execution from the table", async () => {
    montar();
    await userEvent.click(await screen.findByText("ATL-157"));
    expect(screen.getByTestId("sonda")).toHaveTextContent("/executions/ATL-157");
  });
  it("opens the execution from Answer", async () => {
    montar();
    await userEvent.click(await screen.findByRole("button", { name: "Answer" }));
    expect(screen.getByTestId("sonda")).toHaveTextContent("/executions/COM-89");
  });
  it("Answer opens the execution focused on the answer", async () => {
    montar();
    await userEvent.click(await screen.findByRole("button", { name: "Answer" }));
    expect(screen.getByTestId("sonda")).toHaveTextContent("/executions/COM-89");
    expect(screen.getByTestId("sonda-state")).toHaveTextContent('{"focus":"answer"}');
  });
  describe("Approve merge", () => {
    const SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678";
    const merge = { ...item, merge_approval: true, files: ["CLAUDE.md", ".factory.toml"], sha: SHA, sha_short: "a1b2c3d" };
    const posts = () => fetchMock.mock.calls.filter((c) => c[1]?.method === "POST");
    beforeEach(() => {
      overview = () => resposta(200, { ...OVERVIEW, needs_you: [merge] });
    });
    it("confirms and hides the item", async () => {
      montar();
      await userEvent.click(await screen.findByRole("button", { name: "Approve merge" }));
      expect(screen.getByRole("dialog")).toHaveTextContent("Approve merge of COM-89?");
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
      expect(posts()).toHaveLength(0);
      await userEvent.click(screen.getByRole("button", { name: "Approve merge" }));
      const antes = chamadas("/api/overview");
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve merge" }));
      await waitFor(() => expect(posts()).toHaveLength(1));
      expect(posts()[0][0]).toBe("/api/executions/COM-89/approve-merge");
      expect(JSON.parse(posts()[0][1].body)).toEqual({ sha: SHA });
      expect(await screen.findByText("Merge approved")).toBeInTheDocument();
      await waitFor(() => expect(screen.queryByTestId("question-card")).toBeNull());
      await waitFor(() => expect(chamadas("/api/overview")).toBeGreaterThan(antes));
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    it("error keeps the dialog and offers Retry", async () => {
      post = () => resposta(502);
      montar();
      await userEvent.click(await screen.findByRole("button", { name: "Approve merge" }));
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve merge" }));
      expect(await screen.findByText("Couldn't approve the merge")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      expect(screen.getByTestId("question-card")).toBeInTheDocument();
    });
    const NOVO_SHA = "ffffffffffffffffffffffffffffffffffffffff";
    const mudado = { ...merge, sha: NOVO_SHA, sha_short: "fffffff" };
    async function conflito() {
      post = () => resposta(409);
      montar();
      await userEvent.click(await screen.findByRole("button", { name: "Approve merge" }));
      overview = () => resposta(200, { ...OVERVIEW, needs_you: [mudado] });
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve merge" }));
      await screen.findByText("Couldn't approve the merge");
    }
    it("409 closes the dialog and reloads", async () => {
      const antes = chamadas("/api/overview");
      await conflito();
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      await waitFor(() => expect(chamadas("/api/overview")).toBeGreaterThan(antes));
      expect(screen.getByTestId("question-card")).toBeInTheDocument();
    });
    it("Retry after 409 resends the confirmed sha", async () => {
      await conflito();
      post = () => resposta(200, { status: "posted", comment_id: "x", sha: SHA });
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));
      await waitFor(() => expect(posts()).toHaveLength(2));
      expect(JSON.parse(posts()[1][1].body)).toEqual({ sha: SHA });
    });
    it("reopening after 409 and confirming sends the new sha", async () => {
      await conflito();
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      post = () => resposta(200, { status: "posted", comment_id: "x", sha: NOVO_SHA });
      await userEvent.click(await screen.findByRole("button", { name: "Approve merge" }));
      expect(within(screen.getByRole("dialog")).getByText("fffffff")).toBeInTheDocument();
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve merge" }));
      await waitFor(() => expect(posts()).toHaveLength(2));
      expect(JSON.parse(posts()[1][1].body)).toEqual({ sha: NOVO_SHA });
    });
  });
  it("loading", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    montar();
    expect(screen.getByRole("status", { name: "Loading overview" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
  });
  it("new workspace", async () => {
    health = () => resposta(200, NOVO);
    montar();
    expect(await screen.findByText("Connect your first project")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read setup guide" })).toHaveAttribute(
      "href",
      "https://github.com/joaovitorzanardo/software-factory/blob/main/README.md#setup",
    );
    expect(screen.queryByText("$412.80")).toBeNull();
  });
  it("no webhook, nothing to show", async () => {
    health = () => resposta(200, SEM_WEBHOOK);
    overview = () => resposta(200, { ...OVERVIEW, needs_you: [], active: [] });
    montar();
    expect(await screen.findByText("No events from Linear")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Check webhook" })).toHaveAttribute(
      "href",
      "https://github.com/joaovitorzanardo/software-factory/blob/main/README.md#webhook-do-linear",
    );
    expect(screen.queryByText("$412.80")).toBeNull();
  });
  it("no webhook with work on screen", async () => {
    health = () => resposta(200, SEM_WEBHOOK);
    montar();
    expect(await screen.findByText("ATL-157")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("No events from Linear");
  });

  describe("Temporal unreachable", () => {
    beforeEach(() => {
      health = () => resposta(200, { ...DOWN_HEALTH, linear_webhook: { last_received_at: null, recent: false } });
      overview = () => resposta(200, DOWN_OVERVIEW);
    });
    it("shows the alert and turns the live parts off", async () => {
      montar();
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent("Can't reach Temporal");
      expect(alerta).toHaveTextContent("Workflows aren't starting. Webhooks will be retried by Linear.");
      expect(await screen.findByText(/Answering and approving need Temporal/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Answer" })).toBeDisabled();
      expect(screen.getByText("Live state unavailable")).toBeInTheDocument();
      expect(screen.getByText("Active issues unavailable")).toBeInTheDocument();
      expect(screen.getByText("18")).toBeInTheDocument();
      expect(screen.getByText("$412.80")).toBeInTheDocument();
      expect(screen.queryByText("No events from Linear")).toBeNull();
    });
    it("Retry reloads health and overview", async () => {
      montar();
      await screen.findByText("Active issues unavailable");
      const h = chamadas("/api/health");
      const o = chamadas("/api/overview");
      health = () => resposta(200, HEALTH);
      overview = () => resposta(200, OVERVIEW);
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));
      await waitFor(() => expect(screen.queryByText("Can't reach Temporal")).toBeNull());
      expect(chamadas("/api/health")).toBeGreaterThan(h);
      expect(chamadas("/api/overview")).toBeGreaterThan(o);
    });
    it("new workspace with Temporal down", async () => {
      health = () => resposta(200, { ...DOWN_HEALTH, workspace: { projects: 0, new: true } });
      montar();
      expect(await screen.findByText("Connect your first project")).toBeInTheDocument();
      expect(screen.getByRole("alert")).toHaveTextContent("Can't reach Temporal");
    });
  });

  it("API error on first load", async () => {
    overview = () => resposta(500);
    montar();
    expect(await screen.findByText("Can't load the overview")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading overview" })).toBeNull();
  });
  it("keeps data when the API fails later", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    montar();
    expect(await screen.findByText("ATL-157")).toBeInTheDocument();
    overview = () => resposta(500);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SHELL_POLL_MS);
    });
    expect(await screen.findByText("Can't load the overview")).toBeInTheDocument();
    expect(screen.getByText("ATL-157")).toBeInTheDocument();
  });
  it("health fails, overview works", async () => {
    health = () => resposta(500);
    montar();
    expect(await screen.findByText("ATL-157")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading overview" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
  it("401 shows no error alert", async () => {
    overview = () => resposta(401);
    health = () => resposta(401);
    montar();
    await waitFor(() => expect(screen.queryByRole("status", { name: "Loading overview" })).toBeNull());
    expect(screen.queryByText("Can't load the overview")).toBeNull();
    expect(screen.queryByRole("status", { name: "Loading overview" })).toBeNull();
  });

  it("keys questions of one issue apart and drops one on a later poll", async () => {
    const erro = vi.spyOn(console, "error").mockImplementation(() => {});
    const outra = { ...item, comment_id: "c2", waiting_since: "2026-12-09T12:00:00Z" };
    overview = () => resposta(200, { ...OVERVIEW, needs_you: [item, outra] });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    montar();
    await waitFor(() => expect(screen.getAllByTestId("question-card")).toHaveLength(2));
    overview = () => resposta(200, { ...OVERVIEW, needs_you: [outra] });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SHELL_POLL_MS);
    });
    await waitFor(() => expect(screen.getAllByTestId("question-card")).toHaveLength(1));
    expect(erro).not.toHaveBeenCalled();
    erro.mockRestore();
  });
  it("falls back to issue and wait time when comment_id is null", async () => {
    const erro = vi.spyOn(console, "error").mockImplementation(() => {});
    const a = { ...item, comment_id: null };
    const b = { ...item, comment_id: null, waiting_since: "2026-12-09T12:00:00Z" };
    overview = () => resposta(200, { ...OVERVIEW, needs_you: [a, b] });
    montar();
    await waitFor(() => expect(screen.getAllByTestId("question-card")).toHaveLength(2));
    expect(erro).not.toHaveBeenCalled();
    erro.mockRestore();
  });
  it("shows the skeleton right after login, not a blank page", async () => {
    overview = () => resposta(401);
    health = () => resposta(401);
    function Login() {
      const { signIn } = useAuth();
      return <button onClick={() => void signIn("t")}>login</button>;
    }
    fetchMock.mockImplementation((path: string) => {
      if (path === "/api/session") return Promise.resolve(resposta(204));
      if (path === "/api/overview" && sessionStorage.getItem("logado")) return new Promise(() => {});
      if (path === "/api/health" && sessionStorage.getItem("logado")) return Promise.resolve(resposta(200, HEALTH));
      return Promise.resolve(path === "/api/overview" ? overview() : health());
    });
    render(
      <AuthProvider>
        <ToastProvider>
          <MemoryRouter>
            <Login />
            <OverviewPage />
          </MemoryRouter>
        </ToastProvider>
      </AuthProvider>,
    );
    await waitFor(() => expect(chamadas("/api/overview")).toBeGreaterThan(0));
    await act(async () => {});
    expect(screen.queryByRole("status", { name: "Loading overview" })).toBeNull();
    sessionStorage.setItem("logado", "1");
    await userEvent.click(screen.getByRole("button", { name: "login" }));
    expect(await screen.findByRole("status", { name: "Loading overview" })).toBeInTheDocument();
    sessionStorage.removeItem("logado");
  });
  it("ignores stale health when /api/health starts failing", async () => {
    health = () => resposta(200, DOWN_HEALTH);
    overview = () => resposta(200, { ...OVERVIEW, temporal_available: false });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    montar();
    expect(await screen.findByText("Can't reach Temporal")).toBeInTheDocument();
    health = () => resposta(500);
    overview = () => resposta(200, OVERVIEW);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SHELL_POLL_MS);
    });
    await waitFor(() => expect(screen.queryByText("Can't reach Temporal")).toBeNull());
    expect(screen.getByRole("button", { name: "Answer" })).toBeEnabled();
  });
});
