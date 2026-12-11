import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { ToastProvider } from "../components/Toast";

const fetchMock = vi.fn();

function resposta(status: number, corpo?: unknown): Response {
  return new Response(corpo === undefined ? null : JSON.stringify(corpo), { status });
}

const HEADER = { window: null, needs_you_count: 2, linear_url: "https://linear.app/x" };
const HEALTH = {
  temporal: "ok",
  linear_webhook: { last_received_at: null, recent: false },
  workspace: { projects: 1, new: false },
};

function fixture(path: string): Promise<Response> {
  if (path === "/api/header") return Promise.resolve(resposta(200, HEADER));
  if (path === "/api/health") return Promise.resolve(resposta(200, HEALTH));
  return Promise.resolve(resposta(404));
}

function renderEm(path: string) {
  return render(
    <AuthProvider>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <AppRoutes />
        </MemoryRouter>
      </ToastProvider>
    </AuthProvider>,
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AppLayout", () => {
  const rotas: Array<[string, string]> = [
    ["/", "Overview"],
    ["/executions", "Executions"],
    ["/executions/PER-12", "PER-12"],
    ["/projects", "Projects"],
    ["/projects/atlas", "atlas"],
    ["/projects/a%20b", "a b"],
    ["/usage", "Usage"],
    ["/settings", "AI providers"],
    ["/nao-existe", "Not found"],
  ];

  it.each(rotas)("shell on every route: %s", async (path, titulo) => {
    fetchMock.mockImplementation(fixture);
    renderEm(path);
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: titulo })).toBeInTheDocument();
    // Espera os dados da casca chegarem para não deixar atualização pendente.
    expect(await screen.findByTitle("Connected")).toBeInTheDocument();
    expect(screen.getByLabelText("2 questions need you")).toBeInTheDocument();
  });

  it("keeps Projects active on the project detail", async () => {
    fetchMock.mockImplementation(fixture);
    renderEm("/projects/atlas");
    expect(screen.getByRole("link", { name: "Projects" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByTitle("Connected")).toBeInTheDocument();
  });

  it("keeps shell on 401", async () => {
    fetchMock.mockResolvedValue(resposta(401));
    renderEm("/executions/PER-12");
    expect(await screen.findByText("Sign in to the factory")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "PER-12" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTitle("Status unknown")).toBeInTheDocument());
    expect(screen.getByText("Usage unavailable")).toBeInTheDocument();
  });
});
