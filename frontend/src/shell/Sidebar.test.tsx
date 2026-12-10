import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import type { HeaderResponse, HealthResponse } from "../api/types";
import { Sidebar } from "./Sidebar";
import styles from "./Sidebar.module.css";

const header: HeaderResponse = { window: null, needs_you_count: 0, linear_url: "https://linear.app/x" };

function health(temporal: "ok" | "unreachable"): HealthResponse {
  return {
    temporal,
    linear_webhook: { last_received_at: null, recent: false },
    workspace: { projects: 1, new: false },
  };
}

function renderSidebar(
  path: string,
  h: HeaderResponse | null = header,
  s: HealthResponse | null = health("ok"),
) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Sidebar header={h} health={s} />
    </MemoryRouter>,
  );
}

function link(texto: string): HTMLElement {
  const el = screen.getByText(texto).closest("a");
  if (!el) throw new Error(`sem link para ${texto}`);
  return el;
}

describe("Sidebar", () => {
  it("renders the mock labels", () => {
    renderSidebar("/");
    for (const texto of [
      "factory",
      "Factory",
      "All projects · Linear",
      "Overview",
      "Executions",
      "Projects",
      "Usage",
      "Integrations",
      "Settings",
      "Factory workspace",
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
  });

  const casos: Array<[string, string]> = [
    ["/", "Overview"],
    ["/executions/PER-1", "Executions"],
    ["/projects", "Projects"],
    ["/usage", "Usage"],
    ["/settings", "Settings"],
  ];
  it.each(casos)("marks the active item on %s", (path, ativo) => {
    renderSidebar(path);
    for (const rotulo of ["Overview", "Executions", "Projects", "Usage", "Settings"]) {
      if (rotulo === ativo) expect(link(rotulo)).toHaveAttribute("aria-current", "page");
      else expect(link(rotulo)).not.toHaveAttribute("aria-current");
    }
  });

  it("shows the needs-you badge", () => {
    renderSidebar("/", { ...header, needs_you_count: 3 });
    const badge = within(link("Executions")).getByRole("img", { name: "3 questions need you" });
    expect(badge).toHaveTextContent("3");
  });

  it("hides the badge with zero or no header", () => {
    const { unmount } = renderSidebar("/", { ...header, needs_you_count: 0 });
    expect(screen.queryByRole("img", { name: /questions need you/ })).not.toBeInTheDocument();
    unmount();
    renderSidebar("/", null);
    expect(screen.queryByRole("img", { name: /questions need you/ })).not.toBeInTheDocument();
  });

  it("Linear link opens the workspace", () => {
    renderSidebar("/");
    const linear = screen.getByRole("link", { name: "Linear ↗" });
    expect(linear).toHaveAttribute("href", "https://linear.app/x");
    expect(linear).toHaveAttribute("target", "_blank");
    expect(linear).toHaveAttribute("rel", "noreferrer");
  });

  it("hides Linear without a URL", () => {
    renderSidebar("/", { ...header, linear_url: null });
    expect(screen.queryByText("Linear")).not.toBeInTheDocument();
  });

  it("connection dot", () => {
    const { unmount } = renderSidebar("/", header, health("ok"));
    expect(screen.getByRole("img", { name: "Connected" })).toHaveClass(styles.dotSuccess);
    unmount();
    const r2 = renderSidebar("/", header, health("unreachable"));
    expect(screen.getByRole("img", { name: "Temporal unreachable" })).toHaveClass(styles.dotDanger);
    r2.unmount();
    renderSidebar("/", header, null);
    expect(screen.getByRole("img", { name: "Status unknown" })).toHaveClass(styles.dotPending);
  });

  it("dot classes use the status tokens", () => {
    // Confere no CSS que cada classe usa a cor de status certa.
    renderSidebar("/", header, health("ok"));
    const css = Array.from(document.querySelectorAll("style"))
      .map((s) => s.textContent ?? "")
      .join("\n");
    expect(css).toMatch(new RegExp(`\\.${styles.dotSuccess}\\s*\\{[^}]*--color-status-success`));
    expect(css).toMatch(new RegExp(`\\.${styles.dotDanger}\\s*\\{[^}]*--color-status-danger`));
    expect(css).toMatch(new RegExp(`\\.${styles.dotPending}\\s*\\{[^}]*--color-status-pending`));
  });
});
