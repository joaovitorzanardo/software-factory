import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, apiGet, apiSend, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { useToast } from "../../components/Toast";
import type { Provider, ProviderConfig, ProviderId, ProvidersResponse } from "./types";

export const PROVIDERS_POLL_MS = 30_000;

type Mudanca = (c: ProviderConfig) => ProviderConfig;
// Toast de sucesso e como desfazer, dada a config de antes. Sem ele, o sucesso é silencioso.
type Sucesso = { message: string; desfazer: (prev: ProviderConfig) => Mudanca };

const outro = (id: ProviderId): ProviderId => (id === "claude" ? "codex" : "claude");

const trocarOrdem: Mudanca = (c) => ({ primary: outro(c.primary), fallback: c.primary, failover: c.failover });

const mudarFailover =
  (on: boolean): Mudanca =>
  (c) => ({ ...c, fallback: c.fallback ?? outro(c.primary), failover: on });

// Volta a ordem e mantém o failover atual; com ele ligado, o fallback é o outro provedor.
const desfazerOrdem =
  (prev: ProviderConfig): Mudanca =>
  (c) => ({
    primary: prev.primary,
    fallback: c.failover ? outro(prev.primary) : prev.fallback,
    failover: c.failover,
  });

// Volta o failover; o fallback só volta se a ordem não mudou no meio.
const desfazerFailover =
  (prev: ProviderConfig): Mudanca =>
  (c) => ({
    ...c,
    failover: prev.failover,
    fallback: c.primary === prev.primary ? prev.fallback : c.fallback,
  });

// Só config e papéis: os textos são da API e esperam a resposta do PUT.
function comConfig(resposta: ProvidersResponse, config: ProviderConfig): ProvidersResponse {
  const papel = (id: ProviderId): Provider["role"] =>
    id === config.primary ? "primary" : id === config.fallback ? "fallback" : null;
  return {
    ...resposta,
    config,
    providers: resposta.providers.map((p) => ({ ...p, role: papel(p.id) })),
  };
}

export function useProviders(): {
  data: ProvidersResponse | null;
  error: unknown;
  reload: () => void;
  saving: boolean;
  swapOrder: () => void;
  setFailover: (on: boolean) => void;
  disconnect: (p: Pick<Provider, "id" | "label">) => Promise<void>;
} {
  const { authEpoch } = useAuth();
  const { show } = useToast();

  // Último estado conhecido do servidor: resposta de PUT ou GET que não ficou velho.
  // O ref é o que a fila lê; o state é o que a tela mostra.
  const [confirmado, setConfirmado] = useState<ProvidersResponse | null>(null);
  const confirmadoRef = useRef<ProvidersResponse | null>(null);
  // Config da gravação em andamento, por cima do confirmado.
  const [otimista, setOtimista] = useState<ProviderConfig | null>(null);

  const [saving, setSaving] = useState(false);
  const pendentes = useRef(0); // gravações em andamento ou na fila
  const versao = useRef(0); // sobe a cada escrita terminada; um GET de versão anterior é velho
  const fila = useRef<Promise<void>>(Promise.resolve());

  const montado = useRef(true);
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  const confirmar = useCallback((r: ProvidersResponse) => {
    confirmadoRef.current = r;
    if (montado.current) setConfirmado(r);
  }, []);

  // O `data` do polling não é usado: um GET velho passaria por ele.
  const { error, reload } = usePolling(
    async (signal) => {
      const inicio = versao.current;
      const r = await apiGet<ProvidersResponse>("/api/providers", signal);
      if (!signal.aborted && pendentes.current === 0 && inicio === versao.current) confirmar(r);
      return r;
    },
    PROVIDERS_POLL_MS,
    [authEpoch],
  );

  const gravar = useCallback(
    (mudanca: Mudanca, sucesso?: Sucesso) => {
      const executar = async () => {
        // `gravar` só enfileira com algo carregado, e o confirmado nunca volta a null.
        const prev = confirmadoRef.current!.config;
        const nova = mudanca(prev);
        if (montado.current) setOtimista(nova);
        try {
          const r = await apiSend<ProvidersResponse>("PUT", "/api/providers/config", nova);
          confirmar(r!);
          if (sucesso) {
            show({
              kind: "saved",
              message: sucesso.message,
              action: { label: "Undo", onClick: () => gravar(sucesso.desfazer(prev)) },
            });
          }
        } catch (e) {
          if (!(e instanceof UnauthorizedError)) {
            show({
              kind: "error",
              message: "Couldn't save changes",
              action: { label: "Retry", onClick: () => gravar(mudanca, sucesso) },
            });
          }
        } finally {
          versao.current += 1;
          pendentes.current -= 1;
          if (montado.current) {
            setOtimista(null);
            setSaving(pendentes.current > 0);
            // Também na falha: os GETs do meio foram ignorados e o PUT pode ter chegado ao servidor.
            reload();
          }
        }
      };

      if (confirmadoRef.current === null) return;
      pendentes.current += 1;
      if (montado.current) setSaving(true);
      fila.current = fila.current.then(executar);
    },
    [confirmar, reload, show],
  );

  const swapOrder = useCallback(
    () => gravar(trocarOrdem, { message: "Fallback order changed", desfazer: desfazerOrdem }),
    [gravar],
  );

  const setFailover = useCallback(
    (on: boolean) =>
      gravar(mudarFailover(on), {
        message: on ? "Failover turned on" : "Failover turned off",
        desfazer: desfazerFailover,
      }),
    [gravar],
  );

  const disconnect = useCallback(
    async (p: Pick<Provider, "id" | "label">): Promise<void> => {
      try {
        await apiSend("DELETE", `/api/providers/${p.id}/credential`);
        versao.current += 1;
        show({ kind: "saved", message: `${p.label} disconnected` });
        if (montado.current) reload();
      } catch (e) {
        if (e instanceof UnauthorizedError) return;
        // 409: a credencial vem do ambiente; repetir não adianta.
        const semRetry = e instanceof ApiError && e.status === 409;
        show({
          kind: "error",
          message: `Couldn't disconnect ${p.label}`,
          action: semRetry ? undefined : { label: "Retry", onClick: () => void disconnect(p) },
        });
      }
    },
    [reload, show],
  );

  const data = useMemo(
    () => (confirmado && otimista ? comConfig(confirmado, otimista) : confirmado),
    [confirmado, otimista],
  );

  return { data, error, reload, saving, swapOrder, setFailover, disconnect };
}
