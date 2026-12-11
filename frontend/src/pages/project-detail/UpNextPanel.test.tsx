import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { upNextMeta, upNextSubtitle } from "./format";
import { UpNextPanel } from "./UpNextPanel";
import type { UpNext, UpNextItem } from "./types";

function item(n: number, extra: Partial<UpNextItem> = {}): UpNextItem {
  return {
    identifier: `ATL-${n}`,
    title: `Issue ${n}`,
    url: `https://linear.app/acme/issue/ATL-${n}`,
    type: "Feature",
    priority: { value: 1, label: "Urgent" },
    todo_since: null,
    in_todo_s: 2 * 86400 + 60,
    blocked_by: [],
    ...extra,
  };
}

const cinco: UpNextItem[] = [
  item(1),
  item(2),
  item(3),
  item(4),
  item(5, { blocked_by: [{ identifier: "ATL-148", title: "x", state: null, url: null }] }),
];
const upNext: UpNext = { available: true, reason: null, fetched_at: null, total: 12, items: cinco };
const LINEAR = "https://linear.app/acme/project/atlas";

describe("UpNextPanel", () => {
  it("mostra título, subtítulo e as linhas", () => {
    render(<UpNextPanel upNext={upNext} linearUrl={LINEAR} />);
    expect(screen.getByRole("heading", { name: "Up next" })).toBeInTheDocument();
    expect(screen.getByText(upNextSubtitle(5, 12))).toBeInTheDocument();
    const linhas = screen.getAllByRole("listitem");
    expect(linhas).toHaveLength(5);
    cinco.forEach((it, i) => {
      const linha = within(linhas[i]);
      expect(linha.getByText(String(i + 1))).toBeInTheDocument();
      expect(linha.getByText(it.identifier)).toBeInTheDocument();
      expect(linha.getByText(it.title)).toBeInTheDocument();
      expect(linha.getByText(upNextMeta(it))).toBeInTheDocument();
      expect(linha.getByText("Queued")).toBeInTheDocument();
    });
    expect(screen.getAllByText("Feature · Urgent · in To Do for 2d")).toHaveLength(4);
    expect(screen.getByText("Feature · Urgent · waits for ATL-148")).toBeInTheDocument();
  });

  it("a linha é link externo para a issue", () => {
    render(<UpNextPanel upNext={upNext} linearUrl={LINEAR} />);
    const link = within(screen.getAllByRole("listitem")[0]).getByRole("link");
    expect(link).toHaveAttribute("href", cinco[0].url);
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("item sem url não é link", () => {
    render(<UpNextPanel upNext={{ ...upNext, items: [item(1, { url: null })] }} linearUrl={null} />);
    expect(within(screen.getByRole("listitem")).queryByRole("link")).toBeNull();
    expect(screen.getByText("Issue 1")).toBeInTheDocument();
  });

  it("View all in Linear só com linearUrl", () => {
    const { rerender } = render(<UpNextPanel upNext={upNext} linearUrl={LINEAR} />);
    const link = screen.getByRole("link", { name: "View all in Linear ↗" });
    expect(link).toHaveAttribute("href", LINEAR);
    expect(link).toHaveAttribute("target", "_blank");
    rerender(<UpNextPanel upNext={upNext} linearUrl={null} />);
    expect(screen.queryByRole("link", { name: /View all in Linear/ })).toBeNull();
  });

  it("Linear não configurado", () => {
    render(<UpNextPanel upNext={{ available: false, reason: "not_configured", fetched_at: null, total: null, items: [] }} linearUrl={null} />);
    expect(screen.getByText("Linear isn't connected, so the To Do queue can't be shown.")).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("Linear indisponível", () => {
    render(<UpNextPanel upNext={{ available: false, reason: "unavailable", fetched_at: null, total: null, items: [] }} linearUrl={null} />);
    expect(screen.getByText("Couldn't reach Linear. Trying again shortly.")).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("fila vazia", () => {
    render(<UpNextPanel upNext={{ available: true, reason: null, fetched_at: null, total: 0, items: [] }} linearUrl={LINEAR} />);
    expect(screen.getByText("No issues in To Do")).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });
});
