import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { AppRoutes } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { ToastProvider } from "./Toast";

const HEALTH = {
  temporal: "ok",
  linear_webhook: { last_received_at: null, recent: false },
  workspace: { projects: 1, new: false },
};

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        new Response(
          JSON.stringify(
            path === "/api/health" ? HEALTH : { window: null, needs_you_count: 0, linear_url: null },
          ),
          { status: 200 },
        ),
      ),
    ),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function UrlAtual() {
  const { pathname, search } = useLocation();
  return <output data-testid="url">{pathname + search}</output>;
}

async function abrirGaleria() {
  render(
    <AuthProvider>
      <ToastProvider>
        <MemoryRouter initialEntries={["/components"]}>
          <AppRoutes />
          <UrlAtual />
        </MemoryRouter>
      </ToastProvider>
    </AuthProvider>,
  );
  // Espera o polling da casca assentar.
  await screen.findByTitle("Connected");
  return userEvent.setup();
}

const secao = (nome: string) => within(screen.getByRole("region", { name: nome }));

describe("ComponentGallery", () => {
  it("is a page of the shell, outside the sidebar", async () => {
    await abrirGaleria();
    expect(screen.getByRole("heading", { level: 1, name: "Components" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("Factory / Components");
    expect(within(screen.getByRole("navigation", { name: "Main" })).queryByText("Components")).not.toBeInTheDocument();
  });

  it("pipeline components in the six states", async () => {
    await abrirGaleria();
    const s = secao("Pipeline");
    for (const id of ["COM-89", "ATL-157", "ATL-140", "COM-87", "INF-54", "ATL-138"]) expect(s.getByText(id)).toBeInTheDocument();
    for (const t of ["The analysis needs a decision", "Working now", "The execution failed", "Blocked"]) expect(s.getByText(t)).toBeInTheDocument();
    expect(s.getAllByRole("img")).toHaveLength(6);
  });

  it("issue table shows the stage progress", async () => {
    await abrirGaleria();
    expect(secao("Issue table").getAllByRole("img")).toHaveLength(4);
  });

  it("buttons", async () => {
    await abrirGaleria();
    const s = secao("Buttons");
    for (const nome of ["Primary", "Secondary", "Danger", "Ghost"]) {
      expect(s.getByRole("button", { name: nome })).toBeEnabled();
    }
    expect(s.getByRole("button", { name: "Disabled" })).toBeDisabled();
    expect(s.getByRole("link", { name: /Open in Linear/ }).textContent).toBe("Open in Linear  ↗");
  });

  it("status pills, stages and live timer", async () => {
    await abrirGaleria();
    const status = secao("Status");
    expect(status.getAllByTestId("status-pill").map((p) => p.textContent)).toEqual([
      "Running · attempt 3/5", "Waiting for answer", "Stopped", "Failed", "Merged", "Queued",
    ]);
    expect(status.getAllByTestId("live-dot")).toHaveLength(1);
    const etapas = secao("Stage");
    for (const nome of ["Planning", "Implementation", "Review"]) expect(etapas.getByText(nome)).toBeInTheDocument();
    expect(secao("Live timer").getByText("4:32")).toBeInTheDocument();
  });

  it("KPI cards, table, filters and pagination", async () => {
    await abrirGaleria();
    expect(secao("KPI cards").getByText("Active issues")).toBeInTheDocument();
    const tabela = secao("Issue table");
    expect(tabela.getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Issue", "Stage", "Status", "Attempt", "Cost", "Tokens", "Updated",
    ]);
    expect(tabela.getAllByRole("row")).toHaveLength(5);
    for (const nome of ["Answer", "Stop"]) expect(tabela.getByRole("button", { name: nome })).toBeInTheDocument();
    expect(tabela.getByRole("link", { name: /View PR/ })).toBeInTheDocument();
    const filtros = secao("Filters");
    for (const nome of [/^Status/, /^Type/]) expect(filtros.getByRole("combobox", { name: nome })).toBeInTheDocument();
    expect(filtros.getByRole("button", { name: "Last 14 days" })).toHaveAttribute("aria-pressed", "true");
    expect(filtros.getByRole("button", { name: "Custom" })).toBeInTheDocument();
    expect(secao("Pagination").getByText("Showing 1–9 of 42 issues")).toBeInTheDocument();
  });

  it("pagination moves to the next page", async () => {
    const user = await abrirGaleria();
    await user.click(secao("Pagination").getByRole("button", { name: "Next page" }));
    expect(secao("Pagination").getByText("Showing 10–18 of 42 issues")).toBeInTheDocument();
  });

  it("alerts in the four tones and empty state", async () => {
    await abrirGaleria();
    const alertas = secao("Alerts");
    const perigo = alertas.getByText("Temporal is unreachable.").closest("[data-tone]");
    expect(perigo).toHaveAttribute("data-tone", "danger");
    const tons = [...alertas.getAllByRole("alert"), ...alertas.getAllByRole("status")];
    expect(tons.map((a) => a.dataset.tone).sort()).toEqual(["attention", "danger", "info", "success"]);
    expect(secao("Empty state").getByText("No issues yet")).toBeInTheDocument();
  });

  it("stop dialog", async () => {
    const user = await abrirGaleria();
    await user.click(screen.getByRole("button", { name: "Stop COM-89" }));
    const dialogo = screen.getByRole("dialog", { name: "Stop COM-89?" });
    expect(dialogo).toHaveAccessibleDescription(
      "Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume.",
    );
    expect(within(dialogo).getByRole("button", { name: "Stop" })).toHaveAttribute("data-variant", "danger");
    await user.click(within(dialogo).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("generic dialog", async () => {
    const user = await abrirGaleria();
    await user.click(screen.getByRole("button", { name: "Open dialog" }));
    const dialogo = screen.getByRole("dialog", { name: "Example dialog" });
    expect(dialogo).toHaveAttribute("data-width", "560");
    await user.click(within(dialogo).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("approve merge dialog", async () => {
    const user = await abrirGaleria();
    await user.click(screen.getByRole("button", { name: "Approve merge" }));
    const dialogo = screen.getByRole("dialog", { name: "Approve merge of COM-89?" });
    expect(within(dialogo).getAllByRole("listitem").map((i) => i.textContent)).toEqual(["CLAUDE.md", ".factory.toml"]);
    expect(within(dialogo).getByText(/^Merges commit/)).toHaveTextContent("Merges commit a1b2c3d with squash.");
    const aprovar = within(dialogo).getByRole("button", { name: "Approve merge" });
    expect(aprovar).toHaveAttribute("data-variant", "primary");
    await user.click(aprovar);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("toasts", async () => {
    const user = await abrirGaleria();
    await user.click(screen.getByRole("button", { name: "Show saved toast" }));
    expect(screen.getByText("Saved")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show error toast" }));
    expect(screen.getByText("Couldn't save. Check your connection.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show failover toast" }));
    expect(screen.getByText("Failover turned off")).toBeInTheDocument();
  });

  it("filters live in the URL", async () => {
    const user = await abrirGaleria();
    await user.click(screen.getByRole("combobox", { name: /^Status/ }));
    await user.click(screen.getByRole("option", { name: "Failed" }));
    expect(screen.getByTestId("url")).toHaveTextContent(/^\/components\?state=failed$/);
  });
});
