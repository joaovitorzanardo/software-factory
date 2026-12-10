import { useEffect, useId, useRef, type ReactNode } from "react";
import { Button } from "./Button";
import { Dialog } from "./Dialog";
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

// Diálogo de confirmação (Figma 122:2386), sobre o Dialog.
export function ConfirmDialog({ open, title, description, children, confirmLabel, tone, busy = false, onConfirm, onCancel }: ConfirmDialogProps) {
  const id = useId();
  const dialogoRef = useRef<HTMLDivElement>(null);
  const cancelarRef = useRef<HTMLButtonElement>(null);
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

  return (
    <Dialog
      open={open}
      onClose={onCancel}
      dismissible={!busy}
      labelledBy={`${id}-title`}
      describedBy={`${id}-desc`}
      initialFocus={cancelarRef}
      panelRef={dialogoRef}
      footer={
        <>
          <Button ref={cancelarRef} disabled={busy} onClick={onCancel}>
            Cancel
          </Button>
          <Button variant={tone} disabled={busy} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <h2 id={`${id}-title`} className={styles.title}>
        {title}
      </h2>
      <div id={`${id}-desc`} className={styles.described}>
        <p className={styles.description}>{description}</p>
        {children}
      </div>
    </Dialog>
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
