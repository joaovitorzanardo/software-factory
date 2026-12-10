import { useEffect, useRef, type RefObject } from "react";

// Fecha popovers: com `open`, Esc e pointerdown fora de todos os `refs` chamam `onDismiss` (com o motivo).
// Os valores mais recentes ficam num ref: o efeito só reassina quando `open` muda e não
// perde eventos entre renders com `refs`/`onDismiss` novos.
export function useDismiss(open: boolean, refs: RefObject<HTMLElement | null>[], onDismiss: (motivo: "escape" | "outside") => void): void {
  const ultimo = useRef({ refs, onDismiss });
  useEffect(() => {
    ultimo.current = { refs, onDismiss };
  });

  useEffect(() => {
    if (!open) return;
    function aoTeclar(ev: KeyboardEvent) {
      if (ev.key === "Escape") ultimo.current.onDismiss("escape");
    }
    function aoPressionar(ev: PointerEvent) {
      const alvo = ev.target;
      const dentro = ultimo.current.refs.some((r) => alvo instanceof Node && r.current?.contains(alvo));
      if (!dentro) ultimo.current.onDismiss("outside");
    }
    document.addEventListener("keydown", aoTeclar);
    document.addEventListener("pointerdown", aoPressionar);
    return () => {
      document.removeEventListener("keydown", aoTeclar);
      document.removeEventListener("pointerdown", aoPressionar);
    };
  }, [open]);
}
