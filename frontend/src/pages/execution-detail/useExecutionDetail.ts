import { useEffect, useState } from "react";
import { ApiError, apiGet, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { isLive } from "./detail";
import type { ExecutionDetailResponse, SessionDetail } from "./types";

export const LIVE_POLL_MS = 5_000;
export const IDLE_POLL_MS = 30_000;

// Falha marcada com o ref que a causou: o usePolling guarda o último erro mesmo após trocar `deps`.
class DetailLoadError extends Error {
  constructor(
    readonly ref: string,
    readonly causa: unknown,
  ) {
    super("Falha ao carregar o detalhe da execução");
  }
}

// `data` é null enquanto não houver resposta do ref atual (e após 404); `failed` ignora 404 e 401.
export function useExecutionDetail(ref: string): {
  data: ExecutionDetailResponse | null;
  notFound: boolean;
  failed: boolean;
  reload: () => void;
} {
  const { authEpoch } = useAuth();
  const [intervalMs, setIntervalMs] = useState(LIVE_POLL_MS);

  const { data, error, reload } = usePolling(
    async (signal) => {
      try {
        const detail = await apiGet<ExecutionDetailResponse>(`/api/executions/${encodeURIComponent(ref)}`, signal);
        return { ref, detail };
      } catch (e) {
        throw new DetailLoadError(ref, e);
      }
    },
    intervalMs,
    [ref, authEpoch],
  );

  const atual = data?.ref === ref ? data.detail : null;
  const proximo = atual != null && !isLive(atual) ? IDLE_POLL_MS : LIVE_POLL_MS;
  useEffect(() => {
    // Só troca quando há dado do ref atual; sem dado, mantém o intervalo.
    if (atual != null) setIntervalMs(proximo);
  }, [atual, proximo]);

  const erro = error instanceof DetailLoadError && error.ref === ref ? error.causa : null;
  const notFound = erro instanceof ApiError && erro.status === 404;
  const failed = erro != null && !notFound && !(erro instanceof UnauthorizedError);
  return { data: notFound ? null : atual, notFound, failed, reload };
}

// Sessão da key atual; null sem key, enquanto carrega ou com erro.
export function useSessionDetail(key: string | null, intervalMs: number): SessionDetail | null {
  const { authEpoch } = useAuth();
  const { data, error } = usePolling(
    async (signal) => {
      if (key == null) return null;
      const session = await apiGet<SessionDetail>(`/api/sessions/${encodeURIComponent(key)}`, signal);
      return { key, session };
    },
    intervalMs,
    [key, authEpoch],
  );
  // Com erro da carga atual não dá para saber se `data` ainda vale: mostra null.
  if (key == null || error != null) return null;
  return data?.key === key ? data.session : null;
}

type Relogio = { seconds: number; desde: number; agora: number };

// Segundos com relógio local: soma o decorrido desde a última mudança de `seconds` (mesmo método do LiveTimer).
export function useElapsed(seconds: number | null, running: boolean): number | null {
  const [relogio, setRelogio] = useState<Relogio | null>(() => {
    const t = Date.now();
    return seconds == null ? null : { seconds, desde: t, agora: t };
  });

  // Troca de `seconds`: reinicia durante o render, para nunca mostrar o valor antigo.
  let atual = relogio;
  if (seconds == null ? relogio != null : relogio?.seconds !== seconds) {
    const t = Date.now();
    atual = seconds == null ? null : { seconds, desde: t, agora: t };
    setRelogio(atual);
  }

  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setRelogio((r) => (r ? { ...r, agora: Date.now() } : r)), 1000);
    return () => clearInterval(id);
  }, [running, seconds]);

  if (atual == null) return null;
  if (!running) return atual.seconds;
  return atual.seconds + Math.floor((atual.agora - atual.desde) / 1000);
}
