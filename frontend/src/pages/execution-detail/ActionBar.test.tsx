import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ActionBar } from "./ActionBar";
import { DETAIL } from "./fixtures";
import type { ExecutionHeaderData } from "./types";

const running: ExecutionHeaderData = {
  ...DETAIL.header,
  state: "running",
  links: { ...DETAIL.header.links, pr: null, compare: "https://github.com/o/r/compare/main...b" },
};
const pergunta = { text: "Which one?", asked_at: null, merge_approval: false } as unknown as NonNullable<ExecutionHeaderData["question"]>;

describe("ActionBar", () => {
  it("running sem handlers mostra só View diff apontando para o compare", () => {
    render(<ActionBar header={running} />);
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    const diff = screen.getByRole("link", { name: "View diff" });
    expect(diff).toHaveAttribute("href", "https://github.com/o/r/compare/main...b");
    expect(diff).toHaveAttribute("target", "_blank");
    expect(diff).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("running com PR aponta View diff para os arquivos do PR", () => {
    render(<ActionBar header={{ ...running, links: { ...running.links, pr: "https://github.com/o/r/pull/7" } }} />);
    expect(screen.getByRole("link", { name: "View diff" })).toHaveAttribute("href", "https://github.com/o/r/pull/7/files");
  });

  it("running sem PR nem compare não mostra View diff", () => {
    const { container } = render(<ActionBar header={{ ...running, links: { ...running.links, compare: null } }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("running com onStop mostra Stop antes de View diff e chama o handler", () => {
    const onStop = vi.fn();
    render(<ActionBar header={running} onStop={onStop} />);
    const stop = screen.getByRole("button", { name: "Stop" });
    const diff = screen.getByRole("link", { name: "View diff" });
    expect(stop.compareDocumentPosition(diff) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(stop);
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it("waiting mostra Answer e Stop", () => {
    const onAnswer = vi.fn();
    render(<ActionBar header={{ ...running, state: "waiting", question: pergunta }} onAnswer={onAnswer} onStop={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(onAnswer).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View diff" })).not.toBeInTheDocument();
  });

  it("waiting de aprovação de merge mostra Approve merge no lugar de Answer", () => {
    const onApproveMerge = vi.fn();
    const header = { ...running, state: "waiting", question: { ...pergunta, merge_approval: true } };
    render(<ActionBar header={header} onAnswer={() => {}} onApproveMerge={onApproveMerge} />);
    expect(screen.queryByRole("button", { name: "Answer" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve merge" }));
    expect(onApproveMerge).toHaveBeenCalledTimes(1);
  });

  it("merged com PR mostra só View PR", () => {
    render(<ActionBar header={{ ...running, state: "merged", links: { ...running.links, pr: "https://github.com/o/r/pull/7" } }} onStop={() => {}} />);
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View PR ↗" })).toHaveAttribute("href", "https://github.com/o/r/pull/7");
  });

  it("failed sem PR não renderiza nada", () => {
    const { container } = render(<ActionBar header={{ ...running, state: "failed", links: { ...running.links, pr: null } }} />);
    expect(container).toBeEmptyDOMElement();
  });
});
