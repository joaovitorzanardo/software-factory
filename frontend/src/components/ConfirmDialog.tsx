import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Button } from "./Button";
import styles from "./ConfirmDialog.module.css";

type ConfirmDialogProps = {
  open: boolean;
  title: string;
  description: string;
  children?: ReactNode;
  confirmLabel: string;
  tone: "primary" | "danger";
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

// Diálogo de confirmação (Figma 122:2386, overlay 267:4218). Clicar no overlay não fecha.
export function ConfirmDialog({ open, title, description, children, confirmLabel, tone, busy = false, onConfirm, onCancel }: ConfirmDialogProps) {
  const id = useId();
  const dialogoRef = useRef<HTMLDivElement>(null);
  const cancelarRef = useRef<HTMLButtonElement>(null);
  // Valores mais recentes para o listener de document não ficar com closure velha.
  const ultimo = useRef({ busy, onCancel });
  useEffect(() => {
    ultimo.current = { busy, onCancel };
  });

  // Foco inicial e devolução: só quando `open` muda.
  useEffect(() => {
    if (!open) return;
    const abridor = document.activeElement;
    cancelarRef.current?.focus();
    return () => {
      if (abridor instanceof HTMLElement && abridor.isConnected) abridor.focus();
    };
  }, [open]);

  // Busy desabilita os botões e o navegador solta o foco: o foco vai para o diálogo e,
  // ao terminar, volta para Cancel.
  const estavaOcupado = useRef(false);
  useEffect(() => {
    if (!open) {
      estavaOcupado.current = false;
      return;
    }
    if (busy) dialogoRef.current?.focus();
    else if (estavaOcupado.current) cancelarRef.current?.focus();
    estavaOcupado.current = busy;
  }, [open, busy]);

  // Esc e Tab no document: funcionam mesmo se o foco cair no body.
  useEffect(() => {
    if (!open) return;
    function aoTeclar(ev: KeyboardEvent) {
      if (ev.defaultPrevented) return;
      const dialogo = dialogoRef.current;
      if (!dialogo) return;
      if (ev.key === "Escape") {
        if (!ultimo.current.busy) ultimo.current.onCancel();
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
  }, [open]);

  if (!open) return null;
  return createPortal(
    // mousedown prevenido só no overlay nu: não tira o foco do diálogo, e o conteúdo segue selecionável.
    <div className={styles.overlay} data-testid="dialog-overlay" onMouseDown={(ev) => {
        if (ev.target === ev.currentTarget) ev.preventDefault();
      }}>
      <div
        ref={dialogoRef}
        className={styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        aria-describedby={`${id}-desc`}
        tabIndex={-1}
      >
        <h2 id={`${id}-title`} className={styles.title}>
          {title}
        </h2>
        <div id={`${id}-desc`} className={styles.described}>
          <p className={styles.description}>{description}</p>
          {children}
        </div>
        <div className={styles.buttons}>
          <Button ref={cancelarRef} disabled={busy} onClick={onCancel}>
            Cancel
          </Button>
          <Button variant={tone} disabled={busy} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

// Lista em mono do Figma ("Sensitive files").
function MonoList({ items }: { items: string[] }) {
  return (
    <ul className={styles.monoList}>
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  );
}
ConfirmDialog.MonoList = MonoList;
