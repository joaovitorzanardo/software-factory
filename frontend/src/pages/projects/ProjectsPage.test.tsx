import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, useLocation, useNavigate } from "react-router";
import { AuthProvider } from "../../auth/AuthContext";
import { ProjectsPage } from "./ProjectsPage";
import type { ProjectCardData, ProjectsResponse } from "./types";

const fetchMock = vi.fn();

function projeto(id: string, name: string, prefix: string | null, total: number): ProjectCardData {
  return {
    id,
    name,
    prefix,
    description: `${name} description`,
    tokens: { total, cost_usd: 1 },
    cost_series: [],
    cost_7d_usd: 1,
    executions: { total: 10, completed: 9 },
    failures: { count: 1, rate: 0.1, previous_rate: 0.1, trend: "flat" },
    running: 1,
    queued: 0,
    needs_you: false,
    last_activity: null,
  };
}

const ATLAS = projeto("atlas", "Atlas", "ATL", 12_400_000);
const COMMERCE = projeto("commerce", "Commerce", "COM", 7_440_000);
const INFRA = projeto("infra", "Infrastructure", "INF", 4_960_000);

function corpo(extra: Partial<ProjectsResponse> = {}): ProjectsResponse {
  return {
    items: [ATLAS, COMMERCE, INFRA],
    options: { types: ["Bug", "Feature"] },
    temporal_available: true,
    truncated: false,
    ...extra,
  };
}

function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), { status });
}

function Url() {
  return <output data-testid="url">{useLocation().search}</output>;
}

function Nav() {
  const navigate = useNavigate();
  return (
    <>
      <button onClick={() => navigate(-1)}>go back</button>
      <Link to="/projects?q=atlas">sidebar link</Link>
    </>
  );
}

function renderPage(path = "/projects") {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <Url />
        <Nav />
        <ProjectsPage />
      </MemoryRouter>
    </AuthProvider>,
  );
}

const url = () => screen.getByTestId("url").textContent;
const chamadas = () => fetchMock.mock.calls.map(([path]) => String(path));
const nomes = () => screen.getAllByRole("article").map((a) => within(a).getByRole("heading").textContent);

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo())));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("ProjectsPage", () => {
  it("loads the cards", async () => {
    renderPage();
    expect(await screen.findAllByRole("article")).toHaveLength(3);
    expect(chamadas()).toEqual(["/api/projects?period=14d"]);
    expect(screen.getByRole("heading", { level: 1, name: "Projects" })).toBeInTheDocument();
    expect(screen.getByText("3 projects")).toBeInTheDocument();
    expect(screen.getByText("Usage and runs · Last 14 days")).toBeInTheDocument();
    expect(screen.getByText("Updated just now")).toBeInTheDocument();
  });

  it("does not show the mock-only texts", async () => {
    renderPage();
    await screen.findAllByRole("article");
    expect(screen.queryByText("Export projects")).toBeNull();
    expect(screen.queryByText("Sample data")).toBeNull();
    expect(screen.queryByText(/Illustrative data/)).toBeNull();
  });

  it("uses the singular for one project", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [ATLAS] }))));
    renderPage();
    expect(await screen.findByText("1 project")).toBeInTheDocument();
  });

  it("shows a loading status while the first load is pending", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    renderPage();
    expect(screen.getByRole("status", { name: "Loading projects" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Projects" })).toBeInTheDocument();
    expect(screen.queryByText(/Updated/)).toBeNull();
  });

  it("writes the filters to the url and to the request", async () => {
    renderPage();
    await screen.findAllByRole("article");
    await userEvent.click(screen.getByRole("combobox", { name: /Status/ }));
    await userEvent.click(screen.getByRole("option", { name: "Failed" }));
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    await waitFor(() => expect(chamadas()).toContain("/api/projects?state=failed&type=Bug&period=14d"));
    expect(url()).toContain("state=failed");
    expect(url()).toContain("type=Bug");

    await userEvent.click(screen.getByRole("button", { name: "This week" }));
    await waitFor(() => expect(chamadas()).toContain("/api/projects?state=failed&type=Bug&period=week"));
    expect(url()).toContain("period=week");
  });

  it("opens from the url", async () => {
    renderPage("/projects?q=comm&sort=asc&period=week");
    await screen.findAllByRole("article");
    expect(nomes()).toEqual(["Commerce"]);
    expect(screen.getByRole("searchbox", { name: "Search projects" })).toHaveValue("comm");
    expect(screen.getByRole("button", { name: "Sort by: Token usage ↑" })).toBeInTheDocument();
    expect(chamadas()).toEqual(["/api/projects?period=week"]);
  });

  it("keeps every letter when typing fast and does not refetch", async () => {
    renderPage();
    await screen.findAllByRole("article");
    const campo = screen.getByRole("searchbox", { name: "Search projects" });
    await userEvent.type(campo, "infrastructure");
    expect(campo).toHaveValue("infrastructure");
    expect(url()).toContain("q=infrastructure");
    expect(screen.getByText("1 project")).toBeInTheDocument();
    expect(chamadas()).toEqual(["/api/projects?period=14d"]);
  });

  it("finds a project by its prefix", async () => {
    fetchMock.mockImplementation(() =>
      Promise.resolve(json(200, corpo({ items: [projeto("c", "Loja", "COM", 1), ATLAS] }))),
    );
    renderPage();
    await screen.findAllByRole("article");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search projects" }), "com");
    expect(nomes()).toEqual(["Loja"]);
  });

  it("reverses the order with the sort button", async () => {
    renderPage();
    await screen.findAllByRole("article");
    expect(nomes()).toEqual(["Atlas", "Commerce", "Infrastructure"]);
    await userEvent.click(screen.getByRole("button", { name: "Sort by: Token usage ↓" }));
    expect(nomes()).toEqual(["Infrastructure", "Commerce", "Atlas"]);
    expect(url()).toContain("sort=asc");
    await userEvent.click(screen.getByRole("button", { name: "Sort by: Token usage ↑" }));
    expect(nomes()).toEqual(["Atlas", "Commerce", "Infrastructure"]);
    expect(url()).not.toContain("sort");
  });

  it("shows no match for a search and clears the filters", async () => {
    renderPage();
    await screen.findAllByRole("article");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search projects" }), "zzz");
    expect(screen.getByText("No projects match")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("searchbox", { name: "Search projects" })).toHaveValue("");
    expect(url()).not.toContain("q=");
    expect(screen.getAllByRole("article")).toHaveLength(3);
  });

  it("shows no match when a status filter has no items", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [] }))));
    renderPage("/projects?state=failed");
    expect(await screen.findByText("No projects match")).toBeInTheDocument();
    expect(screen.queryByText("Connect your first project")).toBeNull();
  });

  it("invites to connect the first project when there are none", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ items: [] }))));
    renderPage();
    expect(await screen.findByText("Connect your first project")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Read setup guide/ })).toHaveAttribute(
      "href",
      "https://github.com/joaovitorzanardo/software-factory#setup",
    );
  });

  it("shows an error on the first load and retries", async () => {
    fetchMock.mockImplementationOnce(() => Promise.resolve(json(500)));
    renderPage();
    expect(await screen.findByText("Couldn't load projects")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findAllByRole("article")).toHaveLength(3);
    expect(screen.queryByText("Couldn't load projects")).toBeNull();
  });

  it("keeps the cards and warns when a refresh fails", async () => {
    vi.useFakeTimers();
    renderPage();
    await act(async () => {});
    expect(screen.getAllByRole("article")).toHaveLength(3);
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(screen.getAllByRole("article")).toHaveLength(3);
    expect(screen.getByText("Couldn't refresh projects")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load projects")).toBeNull();
  });

  it("does not show the old filter's cards when the new filter fails", async () => {
    renderPage();
    await screen.findAllByRole("article");
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    expect(await screen.findByText("Couldn't load projects")).toBeInTheDocument();
    expect(screen.queryAllByRole("article")).toHaveLength(0);
    expect(screen.queryByText("Couldn't refresh projects")).toBeNull();
  });

  it("does not show the old filter's cards when the new filter gets a 401", async () => {
    renderPage();
    await screen.findAllByRole("article");
    fetchMock.mockImplementation(() => Promise.resolve(json(401)));
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    await waitFor(() => expect(chamadas()).toContain("/api/projects?type=Bug&period=14d"));
    await act(async () => {});
    expect(screen.queryAllByRole("article")).toHaveLength(0);
    expect(screen.queryByText("Couldn't load projects")).toBeNull();
    expect(screen.queryByText(/projects$/)).toBeNull();
  });

  it("shows the loading placeholders, not an empty state, when a new filter loads with nothing to show", async () => {
    renderPage();
    await screen.findAllByRole("article");
    fetchMock.mockImplementation(() => new Promise(() => {}));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search projects" }), "zzz");
    await userEvent.click(screen.getByRole("button", { name: "This week" }));
    expect(screen.queryByText("No projects match")).toBeNull();
    expect(screen.getByRole("status", { name: "Loading projects" })).toBeInTheDocument();
  });

  it("dims the cards while the new filter loads", async () => {
    renderPage();
    await screen.findAllByRole("article");
    fetchMock.mockImplementation(() => new Promise(() => {}));
    await userEvent.click(screen.getByRole("button", { name: "This week" }));
    expect(screen.getAllByRole("article")).toHaveLength(3);
    expect(screen.getAllByRole("article")[0].parentElement).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Usage and runs · This week")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load projects")).toBeNull();
  });

  it("shows no page alert on 401", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(401)));
    renderPage();
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.queryByText("Couldn't load projects")).toBeNull();
    expect(screen.queryByRole("status", { name: "Loading projects" })).toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "Projects" })).toBeInTheDocument();
  });

  it("warns when Temporal is unreachable", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ temporal_available: false }))));
    renderPage();
    expect(await screen.findByText("Can't reach Temporal")).toBeInTheDocument();
  });

  it("warns when the runs were truncated", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ truncated: true }))));
    renderPage();
    expect(await screen.findByText("Some runs aren't counted")).toBeInTheDocument();
  });

  it("hides the previous filter's notices when the new filter fails", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(200, corpo({ temporal_available: false, truncated: true }))));
    renderPage();
    await screen.findByText("Can't reach Temporal");
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await userEvent.click(screen.getByRole("combobox", { name: /Type/ }));
    await userEvent.click(screen.getByRole("option", { name: "Bug" }));
    expect(await screen.findByText("Couldn't load projects")).toBeInTheDocument();
    expect(screen.queryByText(/^Updated/)).toBeNull();
    expect(screen.queryByText("Can't reach Temporal")).toBeNull();
    expect(screen.queryByText("Some runs aren't counted")).toBeNull();
  });

  it("updates the search field when going back and when a link brings a new q", async () => {
    renderPage();
    await screen.findAllByRole("article");
    const campo = screen.getByRole("searchbox", { name: "Search projects" });
    await userEvent.type(campo, "comm");
    await userEvent.click(screen.getByRole("link", { name: "sidebar link" }));
    expect(campo).toHaveValue("atlas");
    await userEvent.click(screen.getByRole("button", { name: "go back" }));
    expect(campo).toHaveValue("comm");
  });

  it("clears status and type but keeps the period and the sort", async () => {
    renderPage("/projects?state=failed&type=Bug&q=zzz&period=week&sort=asc");
    await screen.findAllByRole("article").catch(() => {});
    await userEvent.click(await screen.findByRole("button", { name: "Clear filters" }));
    expect(url()).toContain("period=week");
    expect(url()).toContain("sort=asc");
    expect(url()).not.toMatch(/state=|type=|q=/);
    expect(screen.getByRole("searchbox", { name: "Search projects" })).toHaveValue("");
  });

  it("links to Linear in the footer", async () => {
    renderPage();
    const link = await screen.findByRole("link", { name: "Issue tracking powered by Linear ↗" });
    expect(link).toHaveAttribute("href", "https://linear.app");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });
});
