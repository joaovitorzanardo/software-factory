import { useEffect, useRef, type ReactNode, type ReactPortal, type RefObject } from "react";
import { createPortal } from "react-dom";
import styles from "./Dialog.module.css";

type DialogProps = {
  open: boolean;
  /** Chamado no Esc. */
  onClose: () => void;
  /** Padrão true; false = Esc não fecha. */
  dismissible?: boolean;
  /** Id do título, renderizado por quem usa. */
  labelledBy: string;
  describedBy?: string;
  /** Sem ele (ou se não aceitar foco), o painel recebe o foco. */
  initialFocus?: RefObject<HTMLElement | null>;
  panelRef?: RefObject<HTMLDivElement | null>;
  width?: 480 | 560;
  children: ReactNode;
  /** Sem ele, o rodapé não é renderizado. */
  footer?: ReactNode;
};

// Diálogo modal genérico (Figma 122:2386, overlay 267:4218). Clicar no overlay não fecha.
export function Dialog({ open, onClose, dismissible = true, labelledBy, describedBy, initialFocus, panelRef, width = 480, children, footer }: DialogProps) {
  const proprioRef = useRef<HTMLDivElement>(null);
  const dialogoRef = panelRef ?? proprioRef;
  // Valores mais recentes para o listener de document não ficar com closure velha.
  const ultimo = useRef({ dismissible, onClose, initialFocus });
  useEffect(() => {
    ultimo.current = { dismissible, onClose, initialFocus };
  });

  // Foco inicial e devolução: só quando `open` muda.
  useEffect(() => {
    if (!open) return;
    const abridor = document.activeElement;
    const alvo = ultimo.current.initialFocus?.current;
    alvo?.focus();
    if (!alvo || document.activeElement !== alvo) dialogoRef.current?.focus();
    return () => {
      if (abridor instanceof HTMLElement && abridor.isConnected) abridor.focus();
    };
  }, [open, dialogoRef]);

  // Esc e Tab no document: funcionam mesmo se o foco cair no body.
  useEffect(() => {
    if (!open) return;
    function aoTeclar(ev: KeyboardEvent) {
      if (ev.defaultPrevented) return;
      const dialogo = dialogoRef.current;
      if (!dialogo) return;
      if (ev.key === "Escape") {
        if (ultimo.current.dismissible) ultimo.current.onClose();
        return;
      }
      if (ev.key !== "Tab") return;
      const focaveis = Array.from(dialogo.querySelectorAll<HTMLElement>("button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex='-1'])"));
      ev.preventDefault();
      if (focaveis.length === 0) {
        dialogo.focus();
        return;
      }
      const primeiro = focaveis[0];
      const ultimoEl = focaveis[focaveis.length - 1];
      const ativo = document.activeElement;
      const indice = ativo instanceof HTMLElement ? focaveis.indexOf(ativo) : -1;
      // Fora da lista (body, o próprio diálogo ou elemento não focável por Tab): entra pela ponta.
      if (ev.shiftKey) (indice <= 0 ? ultimoEl : focaveis[indice - 1]).focus();
      else (indice === -1 || indice === focaveis.length - 1 ? primeiro : focaveis[indice + 1]).focus();
    }
    document.addEventListener("keydown", aoTeclar);
    return () => document.removeEventListener("keydown", aoTeclar);
  }, [open, dialogoRef]);

  if (!open) return null;
  return createPortal(
    // mousedown prevenido só no overlay nu: não tira o foco do diálogo, e o conteúdo segue selecionável.
    <div className={styles.overlay} data-testid="dialog-overlay" onMouseDown={(ev) => {
        if (ev.target === ev.currentTarget) ev.preventDefault();
      }}>
      <div
        ref={dialogoRef}
        className={styles.dialog}
        data-width={width}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        tabIndex={-1}
      >
        {children}
        {footer !== undefined && (
          <div className={styles.footer} data-testid="dialog-footer">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
