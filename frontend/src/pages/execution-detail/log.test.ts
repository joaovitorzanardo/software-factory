import { describe, expect, it } from "vitest";
import { LOG_LINES_AI, LOG_LINES_TESTS } from "./fixtures";
import { countByTab, filterLines, formatLogLine, levelTone, linesToText, tabOf } from "./log";
import type { LogLine } from "./types";

const l = (level: string): LogLine => ({ ts: "2026-11-26T14:30:09.000+00:00", level, text: "x" });

describe("regras do log", () => {
  it("ERROR vai para error; INFO, RUN, WARN e desconhecido para info", () => {
    expect(tabOf("ERROR")).toBe("error");
    for (const lv of ["INFO", "RUN", "WARN", "DEBUG"]) expect(tabOf(lv)).toBe("info");
  });
  it("contagens: all = info + error", () => {
    const lines = [l("INFO"), l("WARN"), l("RUN"), l("ERROR")];
    expect(countByTab(lines)).toEqual({ all: 4, info: 3, error: 1 });
  });
  it("filtra por aba e por texto sem diferenciar maiúsculas, ignorando espaços nas pontas", () => {
    expect(filterLines(LOG_LINES_TESTS, "all", "  PAYMENTS ").map((x) => x.text)).toEqual([
      "PASS  payments/gateway.test.ts (9 tests) 2.1s",
      "PASS  payments/refund.test.ts (6 tests) 0.8s",
    ]);
    expect(filterLines(LOG_LINES_TESTS, "error", "")).toEqual([]);
  });
  it("formata a linha copiada com a hora local de 24 h", () => {
    expect(
      formatLogLine({ ts: "2026-11-26T14:30:09.000+00:00", level: "INFO", text: "Sandbox created (template claude)." }),
    ).toBe("14:30:09 INFO Sandbox created (template claude).");
  });
  it("junta as linhas copiadas com quebra de linha", () => {
    expect(linesToText(LOG_LINES_AI.slice(0, 2))).toBe(
      "14:30:09 INFO Sandbox created (template claude).\n14:30:11 INFO Cloned factory/COM-89 at 9c41e2d (depth 50).",
    );
  });
  it("tom de cada nível", () => {
    expect(["INFO", "WARN", "ERROR", "RUN", "X"].map(levelTone)).toEqual([
      "success",
      "attention",
      "danger",
      "running",
      "neutral",
    ]);
  });
});
