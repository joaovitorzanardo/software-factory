import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { flattenSessions } from "./detail";
import { DETAIL, SESSION_AI, SESSION_TESTS } from "./fixtures";
import { SessionHeader } from "./SessionHeader";
import type { SessionDetail, TreeSession } from "./types";

const TODAS = flattenSessions(DETAIL.runs);
const entrada = (key: string) => TODAS.find((f) => f.session.key === key)!;

// Valor do campo pelo rótulo: o irmão logo abaixo do rótulo.
function valor(rotulo: string): HTMLElement {
  return screen.getByText(rotulo).nextElementSibling as HTMLElement;
}

describe("SessionHeader", () => {
  it("mostra o cabeçalho de uma sessão de IA", () => {
    render(<SessionHeader entry={entrada("s-impl-3a")} detail={SESSION_AI} />);
    expect(screen.getByText("Implementation · Attempt 3 · session 1 of 3")).toBeInTheDocument();
    expect(screen.getByText("analyze_failure")).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
    expect(valor("Provider")).toHaveTextContent("Claude");
    expect(valor("Model · skill")).toHaveTextContent("claude-opus-5-5 · systematic-debugging");
    expect(valor("Duration")).toHaveTextContent("41s");
    expect(valor("Tokens")).toHaveTextContent("8.9K · 6.1K in · 2.8K out");
    expect(valor("Cost")).toHaveTextContent("$0.06");
    expect(valor("5h window")).toHaveTextContent("+1%");
    expect(valor("Result")).toHaveTextContent("analysis.md, plan.md");
    expect(valor("Started")).not.toHaveTextContent("—");
  });

  it("omite Attempt na round 0", () => {
    render(<SessionHeader entry={entrada("s-impl-0")} detail={null} />);
    expect(screen.getByText("Implementation · session 1 of 1")).toBeInTheDocument();
  });

  it("mostra o failover do Codex", () => {
    render(<SessionHeader entry={entrada("s-impl-2")} detail={null} />);
    expect(valor("Provider")).toHaveTextContent("Codex");
    expect(valor("Provider")).toHaveTextContent("failover from Claude");
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("mostra n/a (API key) sem window", () => {
    render(<SessionHeader entry={entrada("s-impl-1")} detail={null} />);
    expect(valor("5h window")).toHaveTextContent("n/a (API key)");
  });

  it("traço quando a sessão não tem janela nem API key", () => {
    render(<SessionHeader entry={entrada("s-impl-3b")} detail={null} />);
    expect(valor("5h window")).toHaveTextContent("—");
  });

  it("ignora o detalhe de outra sessão", () => {
    render(<SessionHeader entry={entrada("s-impl-3b")} detail={SESSION_AI} />);
    expect(valor("Model")).toHaveTextContent(/^claude-opus-5-5$/);
    expect(valor("Result")).toHaveTextContent(/^—$/);
  });

  it("sem model nem skills mostra traço", () => {
    const sem = { ...entrada("s-impl-3b"), session: { ...entrada("s-impl-3b").session, model: null } };
    render(<SessionHeader entry={sem} detail={null} />);
    expect(valor("Model")).toHaveTextContent(/^—$/);
  });

  it("mostra a sessão de testes rodando com o timer ao vivo", () => {
    render(<SessionHeader entry={entrada("s-impl-3c")} detail={SESSION_TESTS} />);
    expect(screen.getByText("Implementation · Attempt 3 · session 3 of 3")).toBeInTheDocument();
    expect(valor("Provider")).toHaveTextContent("None · test command");
    expect(valor("Command")).toHaveTextContent("npm test");
    expect(valor("Tokens")).toHaveTextContent("— (no AI)");
    expect(valor("Cost")).toHaveTextContent(/^—$/);
    expect(valor("5h window")).toHaveTextContent(/^—$/);
    expect(valor("Result")).toHaveTextContent("Running");
    expect(valor("Duration")).toHaveTextContent("0:31 · running");
    expect(screen.getAllByText("0:31").length).toBeGreaterThan(0);
  });

  afterEach(() => vi.useRealTimers());

  it("o Duration de testes rodando acompanha o relógio", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    render(<SessionHeader entry={entrada("s-impl-3c")} detail={SESSION_TESTS} />);
    expect(valor("Duration")).toHaveTextContent("0:31 · running");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(valor("Duration")).toHaveTextContent("0:34 · running");
  });

  it("o Duration de IA rodando acompanha o relógio", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    const base = entrada("s-impl-3a");
    const entry = { ...base, session: { ...base.session, status: "running", duration_s: 41 } };
    render(<SessionHeader entry={entry} detail={null} />);
    expect(valor("Duration")).toHaveTextContent("41s");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(valor("Duration")).toHaveTextContent("44s");
  });

  it("status stale do detalhe troca o timer pela tag", () => {
    const base = entrada("s-impl-3c");
    const detail: SessionDetail = { ...SESSION_TESTS, status: "stale" };
    render(<SessionHeader entry={base} detail={detail} />);
    expect(screen.getByText("No recent output")).toBeInTheDocument();
    expect(screen.queryByText("0:31", { selector: "span" })).toBeNull();
    expect(screen.queryByText(/· running$/)).toBeNull();
  });

  it("sem model nem skills o rótulo é só Model quando não há skills", () => {
    render(<SessionHeader entry={entrada("s-impl-3b")} detail={null} />);
    expect(screen.getByText("Model")).toBeInTheDocument();
    expect(screen.queryByText("Model · skill")).toBeNull();
  });

  function testes(over: Partial<TreeSession>) {
    const base = entrada("s-impl-3c");
    return { ...base, session: { ...base.session, status: "failed", ...over } };
  }

  it("testes falhados usam a primeira linha do failure_summary", () => {
    render(<SessionHeader entry={testes({ failure_summary: "checkout.test.ts: timeout\nstack…" })} detail={null} />);
    expect(valor("Result")).toHaveTextContent(/^checkout\.test\.ts: timeout$/);
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("testes falhados só com failing_count", () => {
    render(<SessionHeader entry={testes({ failing_count: 2 })} detail={null} />);
    expect(valor("Result")).toHaveTextContent("2 failing");
  });

  it("testes falhados sem detalhes", () => {
    render(<SessionHeader entry={testes({})} detail={null} />);
    expect(valor("Result")).toHaveTextContent(/^Failed$/);
  });

  it("testes que passaram", () => {
    render(<SessionHeader entry={testes({ status: "passed", duration_s: 12 })} detail={null} />);
    expect(screen.getAllByText("Passed")).toHaveLength(2);
    expect(valor("Duration")).toHaveTextContent("12s");
  });

  it.each([
    ["stale", "No recent output"],
    ["timeout", "Timed out"],
    ["interrupted", "Interrupted"],
    ["weird", "Weird"],
  ])("tag do status %s", (status, texto) => {
    const base = entrada("s-impl-0");
    render(<SessionHeader entry={{ ...base, session: { ...base.session, status } }} detail={null} />);
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("campos nulos nunca viram NaN nem null", () => {
    const base = entrada("s-impl-0");
    const session: TreeSession = { ...base.session, tokens: null, duration_s: null, started_at: null, model: null, auth_kind: null };
    const { container } = render(<SessionHeader entry={{ ...base, session }} detail={null as SessionDetail | null} />);
    expect(container.textContent).not.toMatch(/NaN|null|undefined/);
    expect(valor("Cost")).toHaveTextContent(/^—$/);
    expect(valor("Duration")).toHaveTextContent(/^—$/);
  });
});
