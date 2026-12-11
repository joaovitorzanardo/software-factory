import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, apiGet, apiSend, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { useToast } from "../../components/Toast";
import { UNREADABLE } from "./texts";
import type { Provider, ProviderConfig, ProviderId, ProvidersResponse, TestResult } from "./types";

export const PROVIDERS_POLL_MS = 30_000;

type Mudanca = (c: ProviderConfig) => ProviderConfig;
// Campo que cada ação muda e que o Undo dela confere no servidor.
type Campo = "failover" | "primary";
// Toast de sucesso e o campo que o Undo volta. Sem ele, o sucesso é silencioso.
type Sucesso = { message: string; campo: Campo };
// Undo: config de antes da ação e a que o servidor gravou por ela.
type Desfazer = { campo: Campo; prev: ProviderConfig; gravada: ProviderConfig };

// Erro do PUT da chave, para o campo mostrar inline.
export type SaveKeyError = "invalid" | "env_managed" | "no_master_key" | "failed";

const UNDO_STALE = "Couldn't undo: settings changed since.";

const outro = (id: ProviderId): ProviderId => (id === "claude" ? "codex" : "claude");

const trocarOrdem: Mudanca = (c) => ({ primary: outro(c.primary), fallback: c.primary, failover: c.failover });

const mudarFailover =
  (on: boolean): Mudanca =>
  (c) => ({ ...c, fallback: c.fallback ?? outro(c.primary), failover: on });

// Volta só o campo da ação sobre a config atual do servidor.
function desfeita({ campo, prev }: Desfazer, atual: ProviderConfig): ProviderConfig {
  if (campo === "failover") {
    return { ...atual, failover: prev.failover, fallback: prev.failover ? (atual.fallback ?? outro(atual.primary)) : atual.fallback };
  }
  // Mantém o failover atual; com ele ligado, o fallback é o outro provedor.
  return { primary: prev.primary, fallback: atual.failover ? outro(prev.primary) : prev.fallback, failover: atual.failover };
}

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
  disconnect: (p: Pick<Provider, "id" | "label">) => Promise<boolean>;
  testing: ReadonlySet<ProviderId>;
  testConnection: (p: Pick<Provider, "id" | "label">) => Promise<void>;
  saveApiKey: (p: Pick<Provider, "id" | "label">, value: string) => Promise<SaveKeyError | null>;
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

  // Põe um trabalho de gravação na fila; ao fim, libera a tela e recarrega.
  // Também roda com a tela desmontada (o Undo vem de um toast que sobrevive a ela): sem setState aí.
  const enfileirar = useCallback(
    (trabalho: () => Promise<void>) => {
      // Só enfileira com algo carregado, e o confirmado nunca volta a null.
      if (confirmadoRef.current === null) return;
      pendentes.current += 1;
      if (montado.current) setSaving(true);
      fila.current = fila.current.then(async () => {
        try {
          await trabalho();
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
      });
    },
    [reload],
  );

  const salvar = useCallback(
    async (nova: ProviderConfig): Promise<ProvidersResponse> => {
      if (montado.current) setOtimista(nova);
      const r = (await apiSend<ProvidersResponse>("PUT", "/api/providers/config", nova))!;
      confirmar(r);
      return r;
    },
    [confirmar],
  );

  const falhou = useCallback(
    (e: unknown, repetir: () => void) => {
      if (e instanceof UnauthorizedError) return;
      show({ kind: "error", message: "Couldn't save changes", action: { label: "Retry", onClick: repetir } });
    },
    [show],
  );

  // O Undo lê a config do servidor na vez dele e não usa nada guardado nesta instância.
  const desfazer = useCallback(
    function desfazerAgora(d: Desfazer) {
      enfileirar(async () => {
        try {
          const atual = (await apiGet<ProvidersResponse>("/api/providers")).config;
          if (atual[d.campo] !== d.gravada[d.campo]) {
            show({ kind: "error", message: UNDO_STALE });
            return;
          }
          await salvar(desfeita(d, atual));
        } catch (e) {
          falhou(e, () => desfazerAgora(d));
        }
      });
    },
    [enfileirar, falhou, salvar, show],
  );

  const gravar = useCallback(
    function gravarAgora(mudanca: Mudanca, sucesso?: Sucesso) {
      enfileirar(async () => {
        const prev = confirmadoRef.current!.config;
        try {
          const r = await salvar(mudanca(prev));
          if (sucesso) {
            const d: Desfazer = { campo: sucesso.campo, prev, gravada: r.config };
            show({ kind: "saved", message: sucesso.message, action: { label: "Undo", onClick: () => desfazer(d) } });
          }
        } catch (e) {
          falhou(e, () => gravarAgora(mudanca, sucesso));
        }
      });
    },
    [desfazer, enfileirar, falhou, salvar, show],
  );

  const swapOrder = useCallback(() => gravar(trocarOrdem, { message: "Fallback order changed", campo: "primary" }), [gravar]);

  const setFailover = useCallback(
    (on: boolean) => gravar(mudarFailover(on), { message: on ? "Failover turned on" : "Failover turned off", campo: "failover" }),
    [gravar],
  );

  const disconnect = useCallback(
    // Diz se desconectou; nunca rejeita.
    async (p: Pick<Provider, "id" | "label">): Promise<boolean> => {
      try {
        await apiSend("DELETE", `/api/providers/${p.id}/credential`);
        versao.current += 1;
        show({ kind: "saved", message: `${p.label} disconnected` });
        if (montado.current) reload();
        return true;
      } catch (e) {
        if (e instanceof UnauthorizedError) return false;
        // 409: a credencial vem do ambiente; repetir não adianta.
        const semRetry = e instanceof ApiError && e.status === 409;
        show({
          kind: "error",
          message: `Couldn't disconnect ${p.label}`,
          action: semRetry ? undefined : { label: "Retry", onClick: () => void disconnect(p) },
        });
        return false;
      }
    },
    [reload, show],
  );

  // Testes em voo: o state é o que a tela mostra, o ref é o que barra a segunda chamada.
  const [testing, setTesting] = useState<ReadonlySet<ProviderId>>(new Set());
  const testandoRef = useRef<Set<ProviderId>>(new Set());

  const testConnection = useCallback(
    // Nunca rejeita. Ao fim, ok ou não, recarrega: o resultado vive no servidor.
    async function testarAgora(p: Pick<Provider, "id" | "label">): Promise<void> {
      if (testandoRef.current.has(p.id)) return;
      testandoRef.current.add(p.id);
      if (montado.current) setTesting(new Set(testandoRef.current));
      try {
        const r = await apiSend<TestResult>("POST", `/api/providers/${p.id}/test`);
        if (r?.ok) show({ kind: "saved", message: `${p.label} connection works` });
      } catch (e) {
        if (e instanceof UnauthorizedError) return;
        if (e instanceof ApiError && e.status === 409) {
          // Repetir não adianta: falta credencial ou o servidor não consegue lê-la.
          show({ kind: "error", message: e.code === "no_credential" ? `Connect ${p.label} before testing.` : UNREADABLE });
        } else {
          show({ kind: "error", message: `Couldn't test ${p.label}`, action: { label: "Retry", onClick: () => void testarAgora(p) } });
        }
      } finally {
        testandoRef.current.delete(p.id);
        if (montado.current) {
          setTesting(new Set(testandoRef.current));
          reload();
        }
      }
    },
    [reload, show],
  );

  const saveApiKey = useCallback(
    // O valor digitado só vai no corpo do PUT: nunca em toast, log ou URL.
    async (p: Pick<Provider, "id" | "label">, value: string): Promise<SaveKeyError | null> => {
      try {
        await apiSend("PUT", `/api/providers/${p.id}/credential`, { kind: "api_key", value });
      } catch (e) {
        if (e instanceof ApiError) {
          if (e.status === 422) return "invalid";
          if (e.status === 409) return "env_managed";
          if (e.status === 503) return "no_master_key";
        }
        return "failed";
      }
      versao.current += 1;
      show({ kind: "saved", message: "API key saved" });
      // O card já mostra o novo método enquanto o teste roda.
      if (montado.current) reload();
      void testConnection(p);
      return null;
    },
    [reload, show, testConnection],
  );

  const data = useMemo(
    () => (confirmado && otimista ? comConfig(confirmado, otimista) : confirmado),
    [confirmado, otimista],
  );

  return { data, error, reload, saving, swapOrder, setFailover, disconnect, testing, testConnection, saveApiKey };
}
