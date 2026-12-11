import { describe, expect, it } from "vitest";
import {
  attemptLabel,
  flattenSessions,
  formatClock,
  formatShare,
  formatStarted,
  isLive,
  providerName,
  resolveSelection,
  tokensLine,
  windowCard,
} from "./detail";
import { DETAIL } from "./fixtures";
import type { DetailCardsData, ExecutionDetailResponse, TokensBlock, TreeStage } from "./types";

const pad = (n: number) => String(n).padStart(2, "0");
const implement = DETAIL.runs[1]!;
const tokens = (over: Partial<TokensBlock>): TokensBlock => ({
  input: 0, output: 0, cache_write: 0, cache_read: 0, in: 0, total: 0, cost_usd: null, ...over,
});

describe("providerName", () => {
  it("nomeia provedores", () => {
    expect(providerName("claude")).toBe("Claude");
    expect(providerName("codex")).toBe("Codex");
    expect(providerName("gemini")).toBe("Gemini");
    expect(providerName(null)).toBe("—");
  });
});

describe("formatClock e formatStarted", () => {
  const iso = "2026-11-26T14:27:09Z";
  it("usa a hora local em 24 h", () => {
    const d = new Date(iso);
    expect(formatClock(iso)).toBe(`${pad(d.getHours())}:${pad(d.getMinutes())}`);
    expect(formatClock(iso, true)).toBe(`${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`);
  });
  it("traço para nulo ou inválido", () => {
    expect(formatClock(null)).toBe("—");
    expect(formatClock("lixo")).toBe("—");
    expect(formatStarted(null)).toBe("—");
  });
  it("formata o início como Nov 26, 14:27", () => {
    const d = new Date(iso);
    expect(formatStarted(iso)).toBe(`Nov ${d.getDate()}, ${pad(d.getHours())}:${pad(d.getMinutes())}`);
  });
});

describe("formatShare", () => {
  it("formata a fatia", () => {
    expect(formatShare(0.12)).toBe("12%");
    expect(formatShare(0.01, true)).toBe("+1%");
    expect(formatShare(0.001)).toBe("<1%");
    expect(formatShare(0)).toBe("0%");
    expect(formatShare(null)).toBe("—");
  });
});

describe("tokensLine", () => {
  it("resume tokens", () => {
    expect(tokensLine(tokens({ total: 8900, in: 6100, output: 2800 }))).toBe("8.9K · 6.1K in · 2.8K out");
    expect(tokensLine(null)).toBe("—");
    expect(tokensLine(tokens({ total: 0, in: 0, output: 0 }))).toBe("—");
  });
});

describe("attemptLabel", () => {
  const attempt = (round: number) => implement.attempts.find((a) => a.round === round)!;
  it("rotula a tentativa inicial com a etapa", () => {
    expect(attemptLabel(implement, attempt(0), false)).toBe("Implementation");
  });
  it("numera as demais", () => {
    expect(attemptLabel(implement, attempt(1), false)).toBe("Attempt 1");
    expect(attemptLabel(implement, attempt(3), true)).toBe("Attempt 3 of 5");
    expect(attemptLabel({ ...implement, attempt_limit: null }, attempt(3), true)).toBe("Attempt 3");
  });
});

describe("flattenSessions", () => {
  it("segue a ordem da árvore com índice na tentativa", () => {
    const todas = flattenSessions(DETAIL.runs);
    expect(todas).toHaveLength(7);
    const ultima = todas[todas.length - 1]!;
    expect(ultima.session.kind).toBe("run_tests");
    expect(ultima.index).toBe(3);
    expect(ultima.total).toBe(3);
    expect(ultima.stage.stage).toBe("implement");
    expect(ultima.attempt.round).toBe(3);
  });
});

describe("resolveSelection", () => {
  const padrao = "s-impl-3c";
  it("escolhe a sessão running por padrão", () => {
    expect(resolveSelection(DETAIL.runs, null)).toBe(padrao);
  });
  it("mantém a pedida quando existe", () => {
    expect(resolveSelection(DETAIL.runs, "s-plan-0")).toBe("s-plan-0");
  });
  it("cai na padrão quando a pedida não existe", () => {
    expect(resolveSelection(DETAIL.runs, "nao-existe")).toBe(padrao);
  });
  it("sem running, usa a última sessão", () => {
    const runs: TreeStage[] = DETAIL.runs.map((s) => ({
      ...s,
      attempts: s.attempts.map((a) => ({
        ...a,
        sessions: a.sessions.map((x) => ({ ...x, status: "completed" })),
      })),
    }));
    expect(resolveSelection(runs, null)).toBe(padrao);
  });
  it("com mais de uma running, usa a última", () => {
    const runs = structuredClone(DETAIL.runs);
    runs[0]!.attempts[0]!.sessions[0]!.status = "running";
    expect(resolveSelection(runs, null)).toBe(padrao);
  });
  it("árvore vazia dá null", () => {
    expect(resolveSelection([], null)).toBeNull();
    expect(resolveSelection([{ ...DETAIL.runs[0]!, attempts: [] }], null)).toBeNull();
  });
});

describe("windowCard", () => {
  const cards = DETAIL.cards;
  it("sessão com janela mostra a fatia e o reset", () => {
    const card = windowCard(cards, DETAIL.runs, "s-impl-3a");
    expect(card.label).toBe("5-hour window");
    expect(card.value).toBe("1%");
    expect(card.detail).toBe(`Claude subscription · resets ${formatClock("2026-11-26T18:00:00Z")}`);
  });
  it("sessão por API key mostra o custo", () => {
    const runs = structuredClone(DETAIL.runs);
    const s = runs[1]!.attempts[3]!.sessions[0]!;
    s.auth_kind = "api_key";
    s.window = null;
    expect(windowCard(cards, runs, "s-impl-3a")).toEqual({
      label: "API key",
      value: "$0.06",
      detail: "No 5-hour window (paid per token)",
    });
  });
  it("sessão de testes usa a última sessão de IA anterior com janela", () => {
    expect(windowCard(cards, DETAIL.runs, "s-impl-3c")).toEqual(windowCard(cards, DETAIL.runs, "s-impl-3a"));
  });
  it("sem janela nem API key usa window_share da issue", () => {
    const runs = structuredClone(DETAIL.runs);
    for (const st of runs) for (const a of st.attempts) for (const s of a.sessions) {
      s.window = null;
      s.auth_kind = "subscription";
    }
    expect(windowCard(cards, runs, "s-impl-3a")).toEqual({
      label: "5-hour window",
      value: "12%",
      detail: "Claude subscription",
    });
  });
  it("sem nada mostra traço", () => {
    const vazio: DetailCardsData = { ...cards, window_share: null };
    expect(windowCard(vazio, [], null)).toEqual({ label: "5-hour window", value: "—", detail: "No window data" });
  });
});

describe("isLive", () => {
  const com = (state: string | null, status: string | null): ExecutionDetailResponse => {
    const d = structuredClone(DETAIL);
    d.header.state = state;
    d.header.steps = [];
    for (const st of d.runs) for (const a of st.attempts) a.status = status;
    return d;
  };
  it("verdadeiro para running", () => expect(isLive(DETAIL)).toBe(true));
  it("falso para merged sem nada rodando", () => expect(isLive(com("merged", "completed"))).toBe(false));
  it("verdadeiro para stopped com tentativa running", () => {
    const d = com("stopped", "completed");
    d.runs[1]!.attempts[3]!.status = "running";
    expect(isLive(d)).toBe(true);
  });
  it("verdadeiro para waiting e queued", () => {
    expect(isLive(com("waiting", "completed"))).toBe(true);
    expect(isLive(com("queued", "completed"))).toBe(true);
  });
});
