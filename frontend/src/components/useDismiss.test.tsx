import { fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { useDismiss } from "./useDismiss";

function Caixa({ open, onDismiss }: { open: boolean; onDismiss: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  // refs e callback novos a cada render, como num componente real.
  useDismiss(open, [ref], () => onDismiss());
  return (
    <div>
      <div ref={ref}>dentro</div>
      <p>fora</p>
    </div>
  );
}

describe("useDismiss", () => {
  it("Esc dismisses", () => {
    const onDismiss = vi.fn();
    render(<Caixa open onDismiss={onDismiss} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("pointerdown outside dismisses", () => {
    const onDismiss = vi.fn();
    render(<Caixa open onDismiss={onDismiss} />);
    fireEvent.pointerDown(screen.getByText("fora"));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("pointerdown inside does not dismiss", () => {
    const onDismiss = vi.fn();
    render(<Caixa open onDismiss={onDismiss} />);
    fireEvent.pointerDown(screen.getByText("dentro"));
    expect(onDismiss).not.toHaveBeenCalled();
  });

  it("does nothing when closed", () => {
    const onDismiss = vi.fn();
    render(<Caixa open={false} onDismiss={onDismiss} />);
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.pointerDown(document.body);
    expect(onDismiss).not.toHaveBeenCalled();
  });

  it("uses the latest callback after a re-render", () => {
    const antigo = vi.fn();
    const novo = vi.fn();
    const { rerender } = render(<Caixa open onDismiss={antigo} />);
    rerender(<Caixa open onDismiss={novo} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(antigo).not.toHaveBeenCalled();
    expect(novo).toHaveBeenCalledTimes(1);
  });
});
