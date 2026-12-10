import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { IssueRowData } from "../api/types";
import { Button } from "./Button";
import { IssueTable } from "./IssueTable";

const now = new Date("2026-12-10T12:00:00Z");
const base: IssueRowData = {
  identifier: "PER-12",
  title: "Fix login",
  url: null,
  stage: "implement",
  state: "running",
  attempt: 3,
  attempt_limit: 5,
  tokens: { total: 124602, cost_usd: 8.4 },
  updated_at: "2026-12-10T11:58:00Z",
  steps: [],
};
const rows: IssueRowData[] = [
  base,
  { ...base, identifier: "PER-13", title: "Other", state: "idle", stage: "review", attempt: null, attempt_limit: null, tokens: { total: 0, cost_usd: null } },
];
const dataRows = () => screen.getAllByRole("row").slice(1);

describe("IssueTable", () => {
  it("headers", () => {
    render(<IssueTable rows={rows} now={now} />);
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Issue", "Stage", "Status", "Attempt", "Cost", "Tokens", "Updated",
    ]);
  });

  it("cells", () => {
    render(<IssueTable rows={rows} now={now} />);
    const [r1, r2] = dataRows();
    expect(within(r1).getByTestId("issue-id")).toHaveTextContent("PER-12");
    for (const t of ["Fix login", "Implementation", "Running · attempt 3/5", "3/5", "$8.40", "124,602", "2m ago"]) {
      expect(within(r1).getByText(t)).toBeInTheDocument();
    }
    const cells = within(r2).getAllByRole("cell");
    expect(cells[2]).toHaveTextContent("—");
    expect(cells[4]).toHaveTextContent("—");
  });

  it("numbers right aligned", () => {
    render(<IssueTable rows={rows} now={now} />);
    const cells = within(dataRows()[0]).getAllByRole("cell");
    expect(cells[4]).toHaveAttribute("data-align", "right");
    expect(cells[5]).toHaveAttribute("data-align", "right");
  });

  it("open by click and keyboard", () => {
    const onOpen = vi.fn();
    const { rerender } = render(<IssueTable rows={rows} now={now} onOpen={onOpen} />);
    const linha = dataRows()[0];
    expect(linha).toHaveAttribute("tabindex", "0");
    fireEvent.click(linha);
    expect(onOpen).toHaveBeenCalledWith("PER-12");
    onOpen.mockClear();
    linha.focus();
    fireEvent.keyDown(linha, { key: "Enter" });
    expect(onOpen).toHaveBeenCalledWith("PER-12");
    rerender(<IssueTable rows={rows} now={now} />);
    expect(dataRows()[0]).not.toHaveAttribute("tabindex");
  });

  it("actions", () => {
    const onOpen = vi.fn();
    render(<IssueTable rows={rows} now={now} onOpen={onOpen} renderActions={() => <Button>Answer</Button>} />);
    const botao = within(dataRows()[0]).getByRole("button", { name: "Answer" });
    fireEvent.click(botao);
    fireEvent.keyDown(botao, { key: "Enter" });
    fireEvent.keyDown(botao, { key: " " });
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("queued stage", () => {
    render(<IssueTable rows={[{ ...base, state: "queued", stage: null }]} now={now} />);
    const celulas = within(dataRows()[0]).getAllByRole("cell");
    expect(within(celulas[1]).getByText("Queued")).toBeInTheDocument();
    expect(within(celulas[2]).getByText("Queued")).toBeInTheDocument();
  });

  it("progress and compact tokens", () => {
    render(<IssueTable rows={rows} now={now} tokenStyle="compact" renderProgress={() => <i data-testid="prog" />} />);
    const stage = within(dataRows()[0]).getAllByRole("cell")[1];
    const prog = within(stage).getByTestId("prog");
    const rotulo = within(stage).getByText("Implementation");
    expect(prog.compareDocumentPosition(rotulo) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("124.6K")).toBeInTheDocument();
  });

  it("empty", () => {
    render(<IssueTable rows={[]} now={now} empty={<p>Nothing</p>} />);
    expect(screen.getByText("Nothing")).toBeInTheDocument();
    expect(dataRows()).toHaveLength(0);
  });
});
