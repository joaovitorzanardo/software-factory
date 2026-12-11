import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import styles from "./Toast.module.css";

export type ToastInput = {
  kind: "saved" | "error";
  message: string;
  action?: { label: string; onClick: () => void };
  durationMs?: number;
};

type ToastItem = ToastInput & { id: number };

const DURACAO_PADRAO_MS = 5000;

const ToastContext = createContext<{ show: (t: ToastInput) => void } | null>(null);

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast fora do ToastProvider");
  return ctx;
}

// Um toast (Figma 122:2395). Mouse e foco são motivos independentes de pausa;
// o timer só volta (com a duração inteira) quando nenhum dos dois vale.
function ToastView({ toast, onClose }: { toast: ToastItem; onClose: (id: number) => void }) {
  const [hover, setHover] = useState(false);
  const [foco, setFoco] = useState(false);
  const pausado = hover || foco;
  const { id, durationMs = DURACAO_PADRAO_MS } = toast;

  useEffect(() => {
    // Infinity viraria setTimeout imediato: duração infinita não tem timer.
    if (pausado || !Number.isFinite(durationMs)) return;
    const timer = setTimeout(() => onClose(id), durationMs);
    return () => clearTimeout(timer);
  }, [pausado, durationMs, id, onClose]);

  return (
    <div
      className={styles.toast}
      role={toast.kind === "error" ? "alert" : "status"}
      data-kind={toast.kind}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
      onFocus={() => setFoco(true)}
      onBlur={() => setFoco(false)}
    >
      <span className={styles.dot} aria-hidden="true" />
      <span className={styles.message}>{toast.message}</span>
      {toast.action && (
        <button
          type="button"
          className={styles.action}
          onClick={() => {
            // Fecha antes: um callback que lance não deixa o toast aberto.
            onClose(id);
            toast.action?.onClick();
          }}
        >
          {toast.action.label}
        </button>
      )}
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const proximoId = useRef(0);

  const close = useCallback((id: number) => setToasts((atual) => atual.filter((t) => t.id !== id)), []);
  const show = useCallback((t: ToastInput) => {
    const id = proximoId.current++;
    setToasts((atual) => [...atual, { ...t, id }]);
  }, []);
  const value = useMemo(() => ({ show }), [show]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className={styles.stack}>
        {toasts.map((t) => (
          <ToastView key={t.id} toast={t} onClose={close} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}
