import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { AuthProvider } from "../../auth/AuthContext";
import { ATLAS_EMPTY, ATLAS_FULL } from "./fixtures";
import { ProjectDetailPage } from "./ProjectDetailPage";
import type { ProjectDetailResponse } from "./types";

const fetchMock = vi.fn();

function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), { status });
}

function Local() {
  return <output data-testid="local">{useLocation().pathname}</output>;
}

function Troca() {
  const navigate = useNavigate();
  return <button onClick={() => navigate("/projects/infra")}>go infra</button>;
}

function renderPage(path = "/projects/atlas") {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <Local />
        <Troca />
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetailPage />} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

const chamadas = () => fetchMock.mock.calls.map(([path]) => String(path));
const resposta = (b: ProjectDetailResponse) => () => Promise.resolve(json(200, b));

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(resposta(ATLAS_FULL));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("ProjectDetailPage", () => {
  it("calls the API with the fixed period", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "Atlas" });
    expect(chamadas()).toEqual(["/api/projects/atlas?period=14d"]);
  });

  it("encodes the id", async () => {
    renderPage("/projects/a%20b%2Fc");
    await waitFor(() => expect(chamadas()).toEqual(["/api/projects/a%20b%2Fc?period=14d"]));
  });

  it("shows a loading status before the response", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    renderPage();
    expect(screen.getByRole("status", { name: "Loading project" })).toBeInTheDocument();
  });

  it("shows the full screen", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "Atlas" });
    expect(screen.getByRole("heading", { name: "Performance" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Up next" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "About" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Where time and money go" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Recent issues" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading project" })).toBeNull();
    expect(screen.queryByText(/Review follow-ups/)).toBeNull();
    expect(screen.queryByText(/Illustrative data/)).toBeNull();
    expect(screen.getByText("Stats cover issues merged by the factory in the selected period.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Issue tracking powered by Linear ↗" })).toHaveAttribute("href", "https://linear.app");
  });

  it("lists the recent issues with progress and real status", async () => {
    renderPage();
    await screen.findByRole("heading", { name: "Recent issues" });
    const linhas = screen.getAllByRole("row").filter((r) => within(r).queryByRole("img"));
    expect(linhas).toHaveLength(2);
    expect(within(linhas[0]).getByText("Failed")).toBeInTheDocument();
    expect(within(linhas[1]).getByText("Merged")).toBeInTheDocument();
  });

  it("opens the execution when a row is clicked", async () => {
    renderPage();
    await screen.findByRole("heading", { name: "Recent issues" });
    await userEvent.click(screen.getByText("Fix login redirect"));
    expect(screen.getByTestId("local")).toHaveTextContent("/executions/ATL-140");
  });

  it("shows the empty state", async () => {
    fetchMock.mockImplementation(resposta(ATLAS_EMPTY));
    renderPage();
    expect(await screen.findByText("No issues yet")).toBeInTheDocument();
    expect(screen.getByText("Add the Feature or Bug label to an issue in this project to start planning.")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: /Open in Linear/ });
    expect(links.some((l) => l.getAttribute("href") === ATLAS_EMPTY.header.url)).toBe(true);
    expect(screen.getByRole("heading", { level: 1, name: "Atlas" })).toBeInTheDocument();
    expect(screen.queryByText("Performance")).toBeNull();
    expect(screen.queryByText("Recent issues")).toBeNull();
  });

  it("shows not found on 404", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json(404, { error: "not_found" })));
    renderPage();
    expect(await screen.findByText("Project not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All projects" })).toHaveAttribute("href", "/projects");
  });

  it("shows an error without data and retries", async () => {
    fetchMock.mockImplementationOnce(() => Promise.resolve(json(500)));
    renderPage();
    expect(await screen.findByText("Couldn't load project")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Atlas" })).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load project")).toBeNull();
  });

  it("keeps the data and warns when a refresh fails", async () => {
    vi.useFakeTimers();
    renderPage();
    await act(async () => {});
    expect(screen.getByRole("heading", { level: 1, name: "Atlas" })).toBeInTheDocument();
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(screen.getByRole("heading", { level: 1, name: "Atlas" })).toBeInTheDocument();
    expect(screen.getByText("Couldn't refresh project")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load project")).toBeNull();
  });

  it("warns when Temporal is unreachable", async () => {
    fetchMock.mockImplementation(resposta({ ...ATLAS_FULL, temporal_available: false }));
    renderPage();
    expect(await screen.findByText("Can't reach Temporal")).toBeInTheDocument();
  });

  it("warns when the runs were truncated", async () => {
    fetchMock.mockImplementation(resposta({ ...ATLAS_FULL, truncated: true }));
    renderPage();
    expect(await screen.findByText("Some runs aren't counted")).toBeInTheDocument();
  });

  it("drops the old project when the id changes and the new load is pending", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "Atlas" });
    fetchMock.mockImplementation(() => new Promise(() => {}));
    await userEvent.click(screen.getByRole("button", { name: "go infra" }));
    await waitFor(() => expect(screen.queryByRole("heading", { level: 1, name: "Atlas" })).toBeNull());
    expect(screen.getByRole("status", { name: "Loading project" })).toBeInTheDocument();
  });

  it("does not show the old project when the new id fails", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "Atlas" });
    fetchMock.mockImplementation(() => Promise.resolve(json(500)));
    await userEvent.click(screen.getByRole("button", { name: "go infra" }));
    expect(await screen.findByText("Couldn't load project")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1, name: "Atlas" })).toBeNull();
  });
});
