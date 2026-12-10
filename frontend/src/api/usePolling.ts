import { useCallback, useEffect, useRef, useState } from "react";

// Carrega ao montar, recarrega a cada `intervalMs` e quando `deps` muda.
// Falha de carga mantém o último `data`; o erro fica em `error`.
export function usePolling<T>(
  load: (signal: AbortSignal) => Promise<T>,
  intervalMs: number,
  deps: unknown[] = [],
): { data: T | null; error: unknown; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;

  const reload = useCallback(() => setTick((n) => n + 1), []);

  useEffect(() => {
    let atual: AbortController | null = null;
    const executar = () => {
      atual?.abort();
      const controller = new AbortController();
      atual = controller;
      loadRef
        .current(controller.signal)
        .then((valor) => {
          if (controller.signal.aborted) return;
          setData(valor);
          setError(null);
        })
        .catch((e: unknown) => {
          if (controller.signal.aborted) return;
          setError(e);
        });
    };
    executar();
    const id = setInterval(executar, intervalMs);
    return () => {
      clearInterval(id);
      atual?.abort();
    };
  }, [intervalMs, tick, ...deps]);

  return { data, error, reload };
}
