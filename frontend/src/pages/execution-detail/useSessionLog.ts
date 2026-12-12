import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet, UnauthorizedError } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import type { LogLine, LogPage } from "./types";

export const LOG_POLL_MS = 2_000;
export const LOG_PAGE_LINES = 2_000;

type Estado = { key: string; lines: LogLine[]; done: boolean; loaded: boolean; failed: boolean };
// Progresso da key atual, dono do laço de busca; `cursor` só avança com resposta boa.
type Sessao = Estado & { cursor: number };

export type SessionLog = { lines: LogLine[]; done: boolean; loaded: boolean; failed: boolean; retry: () => void };

const SEM_LINHAS: LogLine[] = [];

// Polling do log com cursor: um pedido por vez; página cheia busca a próxima na hora, senão espera
// LOG_POLL_MS; para em `done`, em erro (`failed`, até o `retry`) e em 401 (volta quando `authEpoch` muda).
// Não usa `usePolling`: lá a chamada é sempre a mesma, aqui o cursor muda a cada resposta.
export function useSessionLog(key: string | null, enabled: boolean): SessionLog {
  const { authEpoch } = useAuth();
  const sessao = useRef<Sessao | null>(null);
  const [estado, setEstado] = useState<Estado | null>(null);
  const [tentativa, setTentativa] = useState(0);
  const retry = useCallback(() => setTentativa((n) => n + 1), []);

  // Troca de key: some com o estado antigo já no render, para nunca mostrar linhas de outra sessão.
  let atual = estado;
  if (estado != null && estado.key !== key) {
    atual = null;
    setEstado(null);
  }

  useEffect(() => {
    if (!enabled || key == null) return;
    // Mesma key (retry, novo authEpoch, StrictMode): continua do cursor guardado; key nova recomeça do 0.
    let s = sessao.current;
    if (s == null || s.key !== key) {
      s = { key, cursor: 0, lines: [], done: false, loaded: false, failed: false };
      sessao.current = s;
    }
    if (s.done) return;
    const sessaoAtual = s;
    let ativo = true;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    const publicar = () => {
      const { cursor: _cursor, ...visivel } = sessaoAtual;
      // Poll sem novidade (mesmas linhas, mesmos flags): mantém o estado e evita re-render.
      setEstado((ant) =>
        ant != null &&
        ant.key === visivel.key &&
        ant.lines === visivel.lines &&
        ant.done === visivel.done &&
        ant.loaded === visivel.loaded &&
        ant.failed === visivel.failed
          ? ant
          : visivel,
      );
    };

    const buscar = async () => {
      let page: LogPage;
      try {
        page = await apiGet<LogPage>(
          `/api/sessions/${encodeURIComponent(key)}/log?cursor=${sessaoAtual.cursor}`,
          controller.signal,
        );
      } catch (e) {
        // Pedido abortado (troca de key, desmontagem) não mexe em nada.
        if (!ativo) return;
        if (!(e instanceof UnauthorizedError)) {
          sessaoAtual.failed = true;
          publicar();
        }
        return;
      }
      if (!ativo) return;
      sessaoAtual.lines = page.lines.length > 0 ? [...sessaoAtual.lines, ...page.lines] : sessaoAtual.lines;
      sessaoAtual.cursor = page.next_cursor;
      sessaoAtual.loaded = true;
      sessaoAtual.failed = false;
      sessaoAtual.done = page.done;
      publicar();
      if (page.done) return;
      if (page.lines.length >= LOG_PAGE_LINES) void buscar();
      else timer = setTimeout(() => void buscar(), LOG_POLL_MS);
    };

    void buscar();
    return () => {
      ativo = false;
      controller.abort();
      clearTimeout(timer);
    };
  }, [key, enabled, authEpoch, tentativa]);

  if (!enabled || key == null) return { lines: SEM_LINHAS, done: true, loaded: true, failed: false, retry };
  if (atual == null) return { lines: SEM_LINHAS, done: false, loaded: false, failed: false, retry };
  return { lines: atual.lines, done: atual.done, loaded: atual.loaded, failed: atual.failed, retry };
}
