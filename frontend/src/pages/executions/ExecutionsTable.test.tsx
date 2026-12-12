import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PIPELINE_EXAMPLES, PIPELINE_NOW } from "../../components/pipelineExamples";
import type { PillState } from "../../components/StatusPill";
import { ExecutionsTable } from "./ExecutionsTable";
import type { ExecutionItem } from "./types";

// Cada exemplo ganha custo, tokens e updated_at; a pergunta ganha os campos extras da API.
const DADOS: Record<PillState, { cost: number | null; tokens: number; updated: string }> = {
  waiting: { cost: 8.4, tokens: 124602, updated: "2026-12-08T12:00:00Z" },
  running: { cost: 3.12, tokens: 82410, updated: "2026-12-10T11:58:00Z" },
  merged: { cost: 6.88, tokens: 210804, updated: "2026-12-09T12:00:00Z" },
  stopped: { cost: 2.4, tokens: 67012, updated: "2026-12-07T12:00:00Z" },
  failed: { cost: 1.97, tokens: 98145, updated: "2026-12-10T07:00:00Z" },
  queued: { cost: null, tokens: 0, updated: "2026-12-10T11:48:00Z" },
};

function item(estado: PillState, extra: Partial<ExecutionItem> = {}): ExecutionItem {
  const base = PIPELINE_EXAMPLES[estado];
  const d = DADOS[estado];
  return {
    ...base,
    tokens: { total: d.tokens, cost_usd: d.cost },
    updated_at: d.updated,
    question: base.question ? { ...base.question, comment_id: "c1", answerable: true } : null,
    ...extra,
  };
}

const ESTADOS: PillState[] = ["waiting", "running", "merged", "stopped", "failed", "queued"];

function montar(over: Partial<Parameters<typeof ExecutionsTable>[0]> = {}) {
  const props = {
    rows: ESTADOS.map((e) => item(e)),
    now: PIPELINE_NOW,
    openId: null,
    onToggle: vi.fn(),
    onOpenExecution: vi.fn(),
    onAnswer: vi.fn(),
    ...over,
  };
  render(<ExecutionsTable {...props} />);
  return props;
}

const linha = (id: string) => screen.getByText(id).closest("tr") as HTMLElement;

describe("ExecutionsTable", () => {
  it("mostra uma linha por issue com progresso, custo, tokens e updated", () => {
    montar();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Issue", "Progress", "Cost", "Tokens", "Updated"]);
    expect(screen.getAllByRole("row")).toHaveLength(7);
    const r = linha("ATL-157");
    for (const t of ["Bulk invite members from CSV", "$3.12", "82,410", "2m ago", "Implementation", "Running"]) {
      expect(within(r).getByText(t)).toBeInTheDocument();
    }
  });

  it("queued sem custo mostra traço", () => {
    montar();
    const r = linha("ATL-138");
    const celulas = within(r).getAllByRole("cell");
    expect(celulas[2]).toHaveTextContent("—");
    expect(celulas[3]).toHaveTextContent("—");
    expect(within(r).getByText("Planning")).toBeInTheDocument();
    expect(within(r).getByText("Queued")).toBeInTheDocument();
  });

  it("state desconhecido não quebra", () => {
    const estranho = item("running", { identifier: "ZZZ-1", state: "idle", stage: null, updated_at: null, tokens: { total: 0, cost_usd: null } });
    const { container } = render(
      <ExecutionsTable rows={[estranho]} now={PIPELINE_NOW} openId="ZZZ-1" onToggle={vi.fn()} onOpenExecution={vi.fn()} onAnswer={vi.fn()} />,
    );
    expect(container.textContent).not.toMatch(/null|undefined/);
    const celulas = within(screen.getByText("ZZZ-1").closest("tr") as HTMLElement).getAllByRole("cell");
    expect(celulas[1]).toHaveTextContent("—");
    expect(celulas[2]).toHaveTextContent("—");
    expect(celulas[3]).toHaveTextContent("—");
    expect(celulas[4]).toHaveTextContent("—");
    expect(screen.getByRole("button", { name: "Open execution →" })).toBeInTheDocument();
  });

  it("clicar na linha ou no chevron chama onToggle", () => {
    const p = montar();
    fireEvent.click(linha("ATL-157"));
    expect(p.onToggle).toHaveBeenLastCalledWith("ATL-157");
    fireEvent.click(screen.getByRole("button", { name: "Expand COM-89" }));
    expect(p.onToggle).toHaveBeenCalledTimes(2);
    expect(p.onToggle).toHaveBeenLastCalledWith("COM-89");
  });

  it("Enter na linha chama onToggle, Enter num botão interno não", () => {
    const p = montar({ openId: "COM-89" });
    fireEvent.keyDown(linha("ATL-157"), { key: "Enter" });
    expect(p.onToggle).toHaveBeenCalledWith("ATL-157");
    fireEvent.keyDown(linha("ATL-157"), { key: " " });
    expect(p.onToggle).toHaveBeenCalledTimes(2);
    fireEvent.keyDown(screen.getByRole("button", { name: "Expand ATL-157" }), { key: "Enter" });
    fireEvent.keyDown(screen.getByRole("button", { name: "Answer" }), { key: "Enter" });
    expect(p.onToggle).toHaveBeenCalledTimes(2);
  });

  it("Disclosure reflete aberto/fechado", () => {
    montar({ openId: "COM-89" });
    expect(screen.getByRole("button", { name: "Collapse COM-89" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Expand ATL-157" })).toHaveAttribute("aria-expanded", "false");
  });

  it.each([
    ["waiting", ["Answer", "View diff", "Open execution →"]],
    ["running", ["View diff", "Open execution →"]],
    ["stopped", ["View diff", "Open execution →"]],
    ["merged", ["View PR ↗", "Open execution →"]],
    ["failed", ["Open execution →"]],
    ["queued", ["Open execution →"]],
  ] as [PillState, string[]][])("ações por estado: %s", (estado, esperado) => {
    // compare em todos para View diff aparecer em waiting/running/stopped
    const it_ = item(estado, { links: { ...PIPELINE_EXAMPLES[estado].links, compare: "https://github.com/o/r/compare/main...b" } });
    render(<ExecutionsTable rows={[it_]} now={PIPELINE_NOW} openId={it_.identifier} onToggle={vi.fn()} onOpenExecution={vi.fn()} onAnswer={vi.fn()} />);
    const barra = screen.getByRole("group", { name: "Actions" });
    const visiveis = [...within(barra).queryAllByRole("button"), ...within(barra).queryAllByRole("link")].map((e) => e.textContent?.replace(/\s+/g, " "));
    expect(visiveis.sort()).toEqual([...esperado].sort());
    if (estado === "merged") {
      expect(within(barra).getByRole("link", { name: /View PR/ })).toHaveAttribute("href", "https://github.com/acme/app/pull/42");
    }
  });

  it("waiting de merge sensível não mostra Answer", () => {
    const base = PIPELINE_EXAMPLES.waiting;
    const it_ = item("waiting", {
      question: { ...base.question!, comment_id: "c1", answerable: true, merge_approval: true },
      links: { ...base.links, compare: "https://github.com/o/r/compare/main...b" },
    });
    render(<ExecutionsTable rows={[it_]} now={PIPELINE_NOW} openId={it_.identifier} onToggle={vi.fn()} onOpenExecution={vi.fn()} onAnswer={vi.fn()} />);
    const barra = screen.getByRole("group", { name: "Actions" });
    const visiveis = [...within(barra).queryAllByRole("button"), ...within(barra).queryAllByRole("link")].map((e) => e.textContent?.replace(/\s+/g, " "));
    expect(visiveis.sort()).toEqual(["Open execution →", "View diff"].sort());
  });

  it("pergunta não answerable não mostra Answer", () => {
    const base = PIPELINE_EXAMPLES.waiting;
    const it_ = item("waiting", { question: { ...base.question!, comment_id: null, answerable: false } });
    render(<ExecutionsTable rows={[it_]} now={PIPELINE_NOW} openId={it_.identifier} onToggle={vi.fn()} onOpenExecution={vi.fn()} onAnswer={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Answer" })).not.toBeInTheDocument();
  });

  it("View diff some sem PR e sem compare", () => {
    montar({ openId: "ATL-157" });
    expect(screen.queryByRole("link", { name: "View diff" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "View diff" })).not.toBeInTheDocument();
  });

  it("clicar em View diff, Answer ou Open in Linear não chama onToggle", () => {
    const comDiff = item("waiting", { links: { ...PIPELINE_EXAMPLES.waiting.links, compare: "https://github.com/o/r/compare/main...b" } });
    const p = montar({ rows: [comDiff], openId: "COM-89" });
    fireEvent.click(screen.getByText("View diff"));
    fireEvent.click(screen.getByRole("button", { name: "Answer" }));
    fireEvent.click(screen.getByText("Open in Linear ↗"));
    fireEvent.click(screen.getByRole("button", { name: "Open execution →" }));
    expect(p.onToggle).not.toHaveBeenCalled();
  });

  it("clicar na área expandida não chama onToggle", () => {
    const p = montar({ openId: "COM-89" });
    fireEvent.click(screen.getByText("Retry with a mocked payment gateway, or fix the real 30s timeout?"));
    expect(p.onToggle).not.toHaveBeenCalled();
  });

  it("Answer chama onAnswer e Open execution chama onOpenExecution com o identifier", () => {
    const p = montar({ openId: "COM-89" });
    fireEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(p.onAnswer).toHaveBeenCalledWith("COM-89");
    fireEvent.click(screen.getByRole("button", { name: "Open execution →" }));
    expect(p.onOpenExecution).toHaveBeenCalledWith("COM-89");
  });
});
