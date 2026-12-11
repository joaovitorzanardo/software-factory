import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DETAIL } from "./fixtures";
import { ExecutionHeader } from "./ExecutionHeader";
import type { ExecutionHeaderData } from "./types";

const base: ExecutionHeaderData = {
  ...DETAIL.header,
  links: { ...DETAIL.header.links, branch: "https://github.com/o/r/tree/factory/COM-89", temporal: "https://temporal.local/wf" },
  branch: "factory/COM-89",
};

function renderiza(header: ExecutionHeaderData, backTo = "/executions?state=running") {
  return render(
    <MemoryRouter>
      <ExecutionHeader header={header} backTo={backTo} />
    </MemoryRouter>,
  );
}

describe("ExecutionHeader", () => {
  beforeEach(() => vi.useFakeTimers({ now: new Date("2026-11-26T14:31:32Z"), toFake: ["setInterval", "clearInterval", "Date"] }));
  afterEach(() => vi.useRealTimers());

  it("mostra voltar, identificador, título e pill com a tentativa", () => {
    renderiza(base);
    expect(screen.getByRole("link", { name: "← All issues" })).toHaveAttribute("href", "/executions?state=running");
    expect(screen.getByText("COM-89")).toBeInTheDocument();
    expect(screen.getByText("Fix checkout timeout")).toBeInTheDocument();
    expect(screen.getByTestId("status-pill")).toHaveTextContent("Running · attempt 3/5");
  });

  it("mostra os links externos em nova aba", () => {
    renderiza(base);
    const linear = screen.getByRole("link", { name: "Open in Linear ↗" });
    expect(linear).toHaveAttribute("href", base.links.linear);
    expect(linear).toHaveAttribute("target", "_blank");
    const branch = screen.getByRole("link", { name: "factory/COM-89" });
    expect(branch).toHaveAttribute("href", base.links.branch);
    expect(branch).toHaveAttribute("target", "_blank");
    const temporal = screen.getByRole("link", { name: "Open in Temporal ↗" });
    expect(temporal).toHaveAttribute("href", base.links.temporal);
    expect(temporal).toHaveAttribute("target", "_blank");
  });

  it("omite Started quando started_at é null", () => {
    renderiza({ ...base, started_at: null });
    const meta = screen.getByTestId("header-meta");
    expect(meta).not.toHaveTextContent("Started");
    expect(meta).toHaveTextContent("Commerce · Bug · Running for");
  });

  it("mostra a linha de meta", () => {
    renderiza(base);
    const meta = screen.getByTestId("header-meta");
    expect(meta).toHaveTextContent("Commerce");
    expect(meta).toHaveTextContent("Bug");
    expect(meta).toHaveTextContent("Started Nov 26,");
    expect(meta).toHaveTextContent("Running for 4m 32s");
    expect(meta).toHaveTextContent("attempt 3 of 5 (asks you in Linear after 5)");
  });

  it("Running for avança com o relógio local", () => {
    renderiza(base);
    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(screen.getByTestId("header-meta")).toHaveTextContent("Running for 4m 35s");
  });

  it("issue merged sem tempo, tentativa e Temporal omite esses itens", () => {
    renderiza({
      ...base,
      state: "merged",
      attempt: null,
      attempt_limit: null,
      running_for_s: null,
      links: { ...base.links, temporal: null, branch: null },
    });
    expect(screen.queryByText(/Running for/)).not.toBeInTheDocument();
    expect(screen.queryByText(/attempt/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Open in Temporal/)).not.toBeInTheDocument();
    expect(screen.getByText("factory/COM-89")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "factory/COM-89" })).not.toBeInTheDocument();
  });
});
