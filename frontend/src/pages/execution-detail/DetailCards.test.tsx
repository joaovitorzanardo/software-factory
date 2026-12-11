import { act, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DetailCards } from "./DetailCards";
import { DETAIL } from "./fixtures";
import type { ExecutionDetailResponse } from "./types";

function card(label: string): HTMLElement {
  return screen.getByText(label).parentElement as HTMLElement;
}

describe("DetailCards", () => {
  beforeEach(() => vi.useFakeTimers({ now: new Date("2026-11-26T14:31:32Z"), toFake: ["setInterval", "clearInterval", "Date"] }));
  afterEach(() => vi.useRealTimers());

  it("mostra os cinco cards com a sessão de IA selecionada", () => {
    render(<DetailCards data={DETAIL} selectedKey="s-impl-3a" />);
    expect(within(card("Total time")).getByText("4m 32s")).toBeInTheDocument();
    expect(within(card("Total time")).getByText(/^since Nov 26, /)).toBeInTheDocument();
    expect(within(card("Tokens")).getByText("124.6K")).toBeInTheDocument();
    expect(within(card("Tokens")).getByText("93.5K in · 31.1K out · 61% cache read")).toBeInTheDocument();
    expect(within(card("Estimated cost")).getByText("$0.84")).toBeInTheDocument();
    expect(within(card("Estimated cost")).getByText("8 AI sessions · 7 Claude, 1 Codex")).toBeInTheDocument();
    expect(within(card("5-hour window")).getByText("1%")).toBeInTheDocument();
    expect(within(card("Fix attempts")).getByText("3 of 5")).toBeInTheDocument();
    expect(within(card("Fix attempts")).getByText("Asks you in Linear after 5")).toBeInTheDocument();
  });

  it("Total time não anda enquanto a issue só está na fila", () => {
    const data: ExecutionDetailResponse = structuredClone(DETAIL);
    data.header.state = "queued";
    data.header.steps = data.header.steps.map((s) => ({ ...s, status: "not_started" }));
    data.runs = [];
    render(<DetailCards data={data} selectedKey={null} />);
    const antes = within(card("Total time")).getByText(/^\d+m \d+s$/).textContent;
    act(() => {
      vi.advanceTimersByTime(5000);
    });
    expect(within(card("Total time")).getByText(antes!)).toBeInTheDocument();
  });

  it("troca o card da janela por API key quando a sessão paga por token", () => {
    const sessao = DETAIL.runs[1]!.attempts[1]!.sessions[0]!;
    const data: ExecutionDetailResponse = structuredClone(DETAIL);
    data.runs[1]!.attempts[1]!.sessions[0] = { ...sessao, tokens: { ...sessao.tokens!, cost_usd: 0.06 } };
    render(<DetailCards data={data} selectedKey="s-impl-1" />);
    expect(within(card("API key")).getByText("$0.06")).toBeInTheDocument();
    expect(within(card("API key")).getByText("No 5-hour window (paid per token)")).toBeInTheDocument();
  });

  it("usa a conta no singular para uma sessão", () => {
    const data = structuredClone(DETAIL);
    data.cards.cost.sessions_by_provider = { codex: 1 };
    render(<DetailCards data={data} selectedKey={null} />);
    expect(screen.getByText("1 AI session · 1 Codex")).toBeInTheDocument();
  });

  it("sem limite de tentativas mostra só o número", () => {
    const data = structuredClone(DETAIL);
    data.header.steps = data.header.steps.map((s) => ({ ...s, attempt_limit: null }));
    render(<DetailCards data={data} selectedKey={null} />);
    expect(within(card("Fix attempts")).getByText("3")).toBeInTheDocument();
    expect(screen.queryByText(/Asks you in Linear/)).not.toBeInTheDocument();
  });

  it("campos vazios viram traço sem NaN, null ou undefined", () => {
    const data = structuredClone(DETAIL);
    data.header = { ...data.header, started_at: null, steps: [] };
    data.runs = [];
    data.cards = {
      total_time_s: null,
      tokens: { input: 0, output: 0, cache_write: 0, cache_read: 0, in: 0, total: 0, cost_usd: null, cache_read_pct: null },
      cost: { cost_usd: null, sessions_by_provider: {} },
      window_share: null,
      fix_attempts: 0,
    };
    const { container } = render(<DetailCards data={data} selectedKey={null} />);
    expect(within(card("Total time")).getByText("—")).toBeInTheDocument();
    expect(within(card("Tokens")).getByText("—")).toBeInTheDocument();
    expect(within(card("Estimated cost")).getByText("—")).toBeInTheDocument();
    expect(within(card("5-hour window")).getByText("—")).toBeInTheDocument();
    expect(within(card("Fix attempts")).getByText("0")).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/NaN|null|undefined/);
  });
});
