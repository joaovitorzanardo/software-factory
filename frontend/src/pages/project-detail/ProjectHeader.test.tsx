import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { headerMeta } from "./format";
import { ProjectHeaderView } from "./ProjectHeader";
import type { ProjectHeader } from "./types";

const base: ProjectHeader = {
  id: "p1",
  name: "Atlas",
  prefix: "ATL",
  url: "https://linear.app/acme/project/atlas",
  repo: "acme/atlas",
  default_branch: "main",
  done: { merged: 42, since: "2026-09-03T00:00:00Z" },
  running: 6,
  repo_url: "https://github.com/acme/atlas",
};

function renderar(header: ProjectHeader) {
  return render(
    <MemoryRouter>
      <ProjectHeaderView header={header} />
    </MemoryRouter>,
  );
}

describe("ProjectHeaderView", () => {
  it("mostra voltar, título, chave e badge", () => {
    renderar(base);
    expect(screen.getByRole("link", { name: "← All projects" })).toHaveAttribute("href", "/projects");
    expect(screen.getByRole("heading", { level: 1, name: "Atlas" })).toBeInTheDocument();
    expect(screen.getByText("ATL")).toBeInTheDocument();
    expect(screen.getByText("6 running")).toBeInTheDocument();
  });

  it("esconde o badge sem issue rodando", () => {
    const { unmount } = renderar({ ...base, running: 0 });
    expect(screen.queryByText(/running/)).toBeNull();
    unmount();
    renderar({ ...base, running: null });
    expect(screen.queryByText(/running/)).toBeNull();
  });

  it("mostra os links externos", () => {
    renderar(base);
    const linear = screen.getByRole("link", { name: /Open in Linear/ });
    expect(linear).toHaveAttribute("href", base.url);
    expect(linear).toHaveAttribute("target", "_blank");
    expect(screen.getByRole("link", { name: /acme\/atlas on GitHub/ })).toHaveAttribute("href", base.repo_url);
  });

  it("omite os links sem URL", () => {
    renderar({ ...base, url: null, repo_url: null });
    expect(screen.queryByRole("link", { name: /Linear/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /GitHub/ })).toBeNull();
  });

  it("mostra a linha de meta e nenhum null", () => {
    const { container } = renderar(base);
    for (const item of headerMeta(base)) expect(container).toHaveTextContent(item);
    expect(headerMeta(base)).toHaveLength(4);
    renderar({ ...base, prefix: null, repo: null, default_branch: null, done: { merged: 0, since: null }, url: null, repo_url: null });
    expect(document.body).not.toHaveTextContent("null");
  });
});
