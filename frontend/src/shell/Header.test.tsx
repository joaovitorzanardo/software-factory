import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import type { HeaderResponse } from "../api/types";
import { breadcrumb } from "./breadcrumb";
import { Header } from "./Header";

const HEADER: HeaderResponse = {
  window: { utilization: 0.62, resets_at: "2026-12-08T17:30:00Z", alert: false },
  needs_you_count: 0,
  linear_url: null,
};

function renderHeader(path: string, header: HeaderResponse | null = HEADER) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Header header={header} />
    </MemoryRouter>,
  );
}

describe("breadcrumb", () => {
  const casos: Array<[string, string[]]> = [
    ["/", ["Factory", "Overview"]],
    ["/executions", ["Factory", "Executions"]],
    ["/executions/", ["Factory", "Executions"]],
    ["/executions/PER-12", ["Factory", "Executions", "PER-12"]],
    ["/executions/PER%2012", ["Factory", "Executions", "PER 12"]],
    ["/projects", ["Factory", "Projects"]],
    ["/projects/atlas", ["Factory", "Projects", "atlas"]],
    ["/projects/atlas/", ["Factory", "Projects", "atlas"]],
    ["/projects/a%20b", ["Factory", "Projects", "a b"]],
    ["/projects/%E0", ["Factory", "Projects", "%E0"]],
    ["/projects/atlas/x", ["Factory", "Not found"]],
    ["/usage", ["Factory", "Usage"]],
    ["/settings", ["Factory", "Settings", "AI providers"]],
    ["/settings/", ["Factory", "Settings", "AI providers"]],
    ["/components", ["Factory", "Components"]],
    ["/components/", ["Factory", "Components"]],
    ["/nao-existe", ["Factory", "Not found"]],
    ["/executions/PER-1/x", ["Factory", "Not found"]],
  ];
  it.each(casos)("%s", (path, esperado) => {
    expect(breadcrumb(path)).toEqual(esperado);
  });

  it("keeps a malformed escape as typed", () => {
    expect(breadcrumb("/executions/%E0")).toEqual(["Factory", "Executions", "%E0"]);
  });
});

describe("Header", () => {
  it("breadcrumb per route", () => {
    renderHeader("/executions/PER-12");
    const nav = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(nav).toHaveTextContent("Factory / Executions / PER-12");
    expect(within(nav).getByText("PER-12")).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByText("Executions")).not.toHaveAttribute("aria-current");
  });

  it("shows the usage meter and the search", () => {
    renderHeader("/");
    expect(screen.getByText("Claude 62% · resets 17:30")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Search issues…")).toBeInTheDocument();
  });

  it("meter is unavailable without header", () => {
    renderHeader("/", null);
    expect(screen.getByText("Usage unavailable")).toBeInTheDocument();
  });

  it("Help and Account are visual only", () => {
    renderHeader("/");
    const help = screen.getByText("Help");
    const account = screen.getByText("Account");
    expect(help.closest("a")).toBeNull();
    expect(account.closest("a")).toBeNull();
    expect(help).not.toHaveAttribute("href");
    expect(account).not.toHaveAttribute("href");
    expect(screen.getByText("E")).toBeInTheDocument();
  });
});
