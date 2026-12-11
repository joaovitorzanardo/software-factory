import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DETAIL } from "./fixtures";
import { RunsTree } from "./RunsTree";
import type { TreeStage } from "./types";

const STEPS = DETAIL.header.steps;
const RUNS = DETAIL.runs;

function tree(over: Partial<Parameters<typeof RunsTree>[0]> = {}) {
  const onSelect = vi.fn();
  const utils = render(<RunsTree steps={STEPS} runs={RUNS} selectedKey="s-impl-3c" onSelect={onSelect} {...over} />);
  return { onSelect, ...utils };
}

describe("RunsTree", () => {
  it("mostra as etapas, com traço em Review e Done sem nó", () => {
    tree();
    for (const nome of ["Planning", "Implementation", "Review", "Done"]) {
      expect(screen.getAllByText(nome).length).toBeGreaterThan(0);
    }
    const review = screen.getByText("Review").closest("li")!;
    expect(within(review).getByText("—")).toBeInTheDocument();
    const done = screen.getByText("Done").closest("li")!;
    expect(within(done).getByText("—")).toBeInTheDocument();
  });

  it("mostra generate_plan direto sob Planning, sem botão de tentativa", () => {
    tree();
    const plan = screen.getByText("Planning").closest("li")!;
    expect(within(plan).getByRole("button", { name: /generate_plan/ })).toBeInTheDocument();
    expect(within(plan).getAllByRole("button")).toHaveLength(1);
  });

  it("lista as tentativas de Implementation e marca as que falharam", () => {
    tree();
    const a0 = screen.getByRole("button", { name: /^Implementation/ });
    const a1 = screen.getByRole("button", { name: /^Attempt 1/ });
    const a2 = screen.getByRole("button", { name: /^Attempt 2/ });
    const a3 = screen.getByRole("button", { name: /^Attempt 3 of 5/ });
    for (const b of [a0, a1, a2]) {
      expect(b).toHaveAttribute("data-status", "failed");
      expect(b.textContent).toContain("✕");
    }
    expect(a3.textContent).not.toContain("✕");
    expect(a3).not.toHaveAttribute("data-status", "failed");
  });

  it("expõe o nome do provedor no ícone da tentativa", () => {
    tree();
    const a2 = screen.getByRole("button", { name: /^Attempt 2/ });
    expect(within(a2).getByRole("img", { name: "Codex" })).toBeInTheDocument();
    expect(a2).toHaveAccessibleName(/Attempt 2.*Codex/);
    const a1 = screen.getByRole("button", { name: /^Attempt 1/ });
    expect(within(a1).getByRole("img", { name: "Claude" })).toBeInTheDocument();
  });

  it("abre só a tentativa da sessão selecionada", () => {
    tree();
    expect(screen.getByRole("button", { name: /^Attempt 3 of 5/ })).toHaveAttribute("aria-expanded", "true");
    for (const nome of [/^Implementation/, /^Attempt 1/, /^Attempt 2/]) {
      expect(screen.getByRole("button", { name: nome })).toHaveAttribute("aria-expanded", "false");
    }
    expect(screen.getByRole("button", { name: /analyze_failure/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /implement_fix/ })).toBeInTheDocument();
    const testes = screen.getByRole("button", { name: /run_tests/ });
    expect(testes).toHaveAttribute("aria-current", "true");
    expect(testes).toHaveTextContent("npm test · no AI");
    expect(testes.querySelector('[data-node="running"]')).not.toBeNull();
    expect(testes).toHaveTextContent("0:31");
  });

  it("abre Attempt 2 no clique e seleciona a sessão do Codex", () => {
    const { onSelect } = tree();
    fireEvent.click(screen.getByRole("button", { name: /^Attempt 2/ }));
    expect(screen.getByRole("button", { name: /^Attempt 2/ })).toHaveAttribute("aria-expanded", "true");
    const item = screen.getByRole("button", { name: /^Attempt 2/ }).closest("li")!;
    const codex = within(item).getByRole("button", { name: /implement_fix/ });
    expect(codex).toHaveTextContent("Codex");
    fireEvent.click(codex);
    expect(onSelect).toHaveBeenCalledWith("s-impl-2");
  });

  it("recolhe uma tentativa aberta ao clicar nela", () => {
    tree();
    fireEvent.click(screen.getByRole("button", { name: /^Attempt 3 of 5/ }));
    expect(screen.getByRole("button", { name: /^Attempt 3 of 5/ })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: /run_tests/ })).toBeNull();
  });

  it("trocar a seleção para a round 1 abre Attempt 1", () => {
    const onSelect = vi.fn();
    const { rerender } = render(<RunsTree steps={STEPS} runs={RUNS} selectedKey="s-impl-3c" onSelect={onSelect} />);
    rerender(<RunsTree steps={STEPS} runs={RUNS} selectedKey="s-impl-1" onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: /^Attempt 1/ })).toHaveAttribute("aria-expanded", "true");
    const atual = screen.getAllByRole("button").filter((b) => b.getAttribute("aria-current") === "true");
    expect(atual).toHaveLength(1);
    expect(atual[0]).toHaveTextContent("implement_fix");
  });

  it("sem sessões nem etapas mostra só o título e No sessions yet", () => {
    tree({ runs: [], steps: [], selectedKey: null });
    expect(screen.getByText("Runs & sessions")).toBeInTheDocument();
    expect(screen.getByText("No sessions yet")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("run_tests sem command usa test command e sessão sem tokens não vira NaN", () => {
    const runs: TreeStage[] = JSON.parse(JSON.stringify(RUNS));
    const sessoes = runs[1]!.attempts[3]!.sessions;
    delete sessoes[2]!.command;
    sessoes[0]!.tokens = null;
    const { container } = tree({ runs });
    expect(screen.getByRole("button", { name: /run_tests/ })).toHaveTextContent("test command · no AI");
    expect(container.textContent).not.toMatch(/NaN|undefined|null/);
  });

  it("etapa sem tentativas mostra a linha com a duração e sem filhos", () => {
    const runs: TreeStage[] = [{ stage: "plan", duration_s: 65, tokens: null, attempt_limit: null, attempts: [] }];
    tree({ runs, selectedKey: null });
    const plan = screen.getByText("Planning").closest("li")!;
    expect(plan).toHaveTextContent("1m 05s");
    expect(within(plan).queryByRole("button")).toBeNull();
  });

  it("sem step correspondente a bolinha da etapa fica vazada", () => {
    const { container } = tree({ steps: [] });
    const bolinha = container.querySelector('[data-stage="plan"] [data-tone]');
    expect(bolinha).toHaveAttribute("data-tone", "pending");
  });
});
