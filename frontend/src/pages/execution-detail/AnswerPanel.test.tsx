import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { QuestionData } from "../../api/types";
import { AnswerPanel } from "./AnswerPanel";

const now = new Date("2026-12-12T12:00:00Z");
const pergunta = (): QuestionData => ({
  text: "Which timeout should checkout use when the payment provider is slow?",
  reason: null,
  reason_text: null,
  created_at: "2026-12-10T12:00:00Z",
  expires_at: "2026-12-17T12:00:00Z",
  expires_soon: false,
  comment_id: "c1",
  merge_approval: false,
  answerable: true,
} as unknown as QuestionData);

const campo = () => screen.getByRole("textbox", { name: "Answer" }) as HTMLTextAreaElement;
const botao = () => screen.getByRole("button", { name: "Answer" });

describe("AnswerPanel", () => {
  it("mostra pergunta, tempos e nota", () => {
    render(<AnswerPanel question={pergunta()} now={now} busy={false} onSubmit={async () => true} />);
    expect(screen.getByRole("region", { name: "Answer" })).toBeInTheDocument();
    expect(screen.getByText("Which timeout should checkout use when the payment provider is slow?")).toBeInTheDocument();
    expect(screen.getByText("waiting 2d · times out in 5d")).toBeInTheDocument();
    expect(campo()).toHaveAttribute("placeholder", "Write your answer…");
    expect(campo()).toHaveAttribute("maxlength", "10000");
    expect(screen.getByText("Your answer is posted as a reply in the Linear thread.")).toBeInTheDocument();
  });

  it("vazio ou só espaços não envia", () => {
    render(<AnswerPanel question={pergunta()} now={now} busy={false} onSubmit={async () => true} />);
    expect(botao()).toBeDisabled();
    fireEvent.change(campo(), { target: { value: "   " } });
    expect(botao()).toBeDisabled();
  });

  it("envia o texto sem espaços nas pontas e limpa no sucesso", async () => {
    const onSubmit = vi.fn(async () => true);
    render(<AnswerPanel question={pergunta()} now={now} busy={false} onSubmit={onSubmit} />);
    fireEvent.change(campo(), { target: { value: "  30s " } });
    fireEvent.click(botao());
    expect(onSubmit).toHaveBeenCalledWith("30s");
    await waitFor(() => expect(campo().value).toBe(""));
  });

  it("falha mantém o texto", async () => {
    const onSubmit = vi.fn(async () => false);
    render(<AnswerPanel question={pergunta()} now={now} busy={false} onSubmit={onSubmit} />);
    fireEvent.change(campo(), { target: { value: "30s" } });
    fireEvent.click(botao());
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(campo().value).toBe("30s");
  });

  it("autoFocus foca o campo", () => {
    render(<AnswerPanel question={pergunta()} now={now} busy={false} autoFocus onSubmit={async () => true} />);
    expect(campo()).toHaveFocus();
  });

  it("re-render com a mesma pergunta não apaga o texto", () => {
    const { rerender } = render(<AnswerPanel question={pergunta()} now={now} busy={false} onSubmit={async () => true} />);
    fireEvent.change(campo(), { target: { value: "rascunho" } });
    rerender(<AnswerPanel question={pergunta()} now={now} busy={false} onSubmit={async () => true} />);
    expect(campo().value).toBe("rascunho");
  });
});
