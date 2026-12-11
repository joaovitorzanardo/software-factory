import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { StackedBar, stageTone, type BarSegment } from "./StackedBar";

const segmentos: BarSegment[] = [
  { key: "plan", label: "Planning", tone: "plan", value: 18.2, text: "Planning · $18.20" },
  { key: "implement", label: "Implementation", tone: "implement", value: 82.1, text: "Implementation · $82.10" },
  { key: "review", label: "Review", tone: "review", value: 0, text: "Review · $0.00" },
];

describe("StackedBar", () => {
  it("descreve a barra e ignora segmento sem valor", () => {
    const { container } = render(<StackedBar label="Atlas" segments={segmentos} size="project" />);
    expect(screen.getByRole("img", { name: "Atlas: Planning · $18.20, Implementation · $82.10" })).toBeInTheDocument();
    const itens = container.querySelectorAll<HTMLElement>("[data-tone]");
    expect(itens).toHaveLength(2);
    expect([...itens].map((i) => i.dataset.tone)).toEqual(["plan", "implement"]);
    expect([...itens].map((i) => i.style.flexGrow)).toEqual(["18.2", "82.1"]);
  });

  it("ignora valor negativo e NaN", () => {
    const { container } = render(
      <StackedBar
        label="Atlas"
        size="kind"
        segments={[
          { ...segmentos[0], value: -1 },
          { ...segmentos[1], value: NaN },
        ]}
      />,
    );
    expect(container.querySelectorAll("[data-tone]")).toHaveLength(0);
  });

  it("aplica a escala à largura", () => {
    const { rerender } = render(<StackedBar label="Atlas" segments={segmentos} size="issue" scale={0.5} />);
    expect(screen.getByRole("img").style.width).toBe("50%");
    rerender(<StackedBar label="Atlas" segments={segmentos} size="issue" scale={NaN} />);
    expect(screen.getByRole("img").style.width).toBe("0%");
    rerender(<StackedBar label="Atlas" segments={segmentos} size="issue" />);
    expect(screen.getByRole("img").style.width).toBe("100%");
  });

  it("mostra o tooltip ao passar o ponteiro", async () => {
    const user = userEvent.setup();
    const { container } = render(<StackedBar label="Atlas" segments={segmentos} size="project" />);
    expect(screen.queryByRole("tooltip")).toBeNull();
    const primeiro = container.querySelector<HTMLElement>("[data-tone]")!;
    await user.hover(primeiro);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Planning · $18.20");
    await user.unhover(primeiro);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("mostra o texto interno do segmento", () => {
    render(<StackedBar label="Mix" size="mix" segments={[{ ...segmentos[0], inner: "18%" }]} />);
    expect(screen.getByText("18%")).toBeInTheDocument();
  });

  it("sem segmentos, só o rótulo", () => {
    const { container } = render(<StackedBar label="Atlas" segments={[]} size="project" />);
    expect(screen.getByRole("img", { name: "Atlas" })).toBeInTheDocument();
    expect(container.querySelector("[data-tone]")).toBeNull();
  });
});

describe("stageTone", () => {
  it("mapeia as etapas e o resto vira other", () => {
    expect(stageTone("plan")).toBe("plan");
    expect(stageTone("implement")).toBe("implement");
    expect(stageTone("review")).toBe("review");
    expect(stageTone("queued")).toBe("other");
  });
});
