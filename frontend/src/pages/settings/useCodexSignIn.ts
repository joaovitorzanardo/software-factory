import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiGet, apiSend, UnauthorizedError } from "../../api/client";
import { useToast } from "../../components/Toast";
import type { DeviceCodeStart, SignInStatus } from "./signin";
import type { Provider } from "./types";

export type CodexSignIn =
  | { phase: "closed" }
  | { phase: "starting" }
  | { phase: "waiting"; code: DeviceCodeStart; opened: boolean }
  | { phase: "expired" | "denied" | "failed" | "lost"; code: DeviceCodeStart; opened: boolean }
  | { phase: "connected"; provider: Provider | null };

const INICIO = "/api/providers/codex/signin";
const TICK_MS = 1000;

export function useCodexSignIn(onConnected: () => void): {
  state: CodexSignIn;
  start: () => void;
  markOpened: () => void;
  cancel: () => void;
  close: () => void;
} {
  const { show } = useToast();
  const [state, setState] = useState<CodexSignIn>({ phase: "closed" });

  // Sobe a cada start/cancel/close/estado terminal; resposta e timer de geração velha se descartam.
  const geracao = useRef(0);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const postGen = useRef<number | null>(null); // geração com POST em voo: um por geração
  const ativo = useRef<string | null>(null); // signin_id esperando, o que o cancelar apaga
  const onConnectedRef = useRef(onConnected);
  onConnectedRef.current = onConnected;

  const limparPoll = useCallback(() => {
    if (pollTimer.current !== null) clearTimeout(pollTimer.current);
    pollTimer.current = null;
  }, []);

  // Encerra o fluxo atual: invalida o que está em voo e para o timer.
  const encerrar = useCallback(() => {
    geracao.current += 1;
    ativo.current = null;
    limparPoll();
  }, [limparPoll]);

  const apagar = useCallback((id: string) => {
    // Melhor esforço: o servidor expira o fluxo sozinho.
    apiSend("DELETE", `${INICIO}/${id}`).catch(() => {});
  }, []);

  const terminar = useCallback(
    (fase: "expired" | "denied" | "failed" | "lost") => {
      // Guarda o id: Cancel num estado terminal ainda apaga o fluxo no servidor.
      const id = ativo.current;
      encerrar();
      ativo.current = id;
      setState((s) => (s.phase === "waiting" ? { ...s, phase: fase } : s));
    },
    [encerrar],
  );

  const consultar = useCallback(
    async function consultarAgora(id: string, g: number, intervaloMs: number) {
      let status: SignInStatus;
      try {
        status = await apiGet<SignInStatus>(`${INICIO}/${id}`);
      } catch (e) {
        if (g !== geracao.current) return;
        if (e instanceof UnauthorizedError) return; // o AuthNotice cuida
        if (e instanceof ApiError && e.status === 404) return terminar("lost");
        // 502, rede etc.: para de consultar; o Retry retoma com um GET na hora.
        show({
          kind: "error",
          message: "Couldn't check sign-in status",
          durationMs: Number.POSITIVE_INFINITY, // fica até o Retry: o polling parou
          action: {
            label: "Retry",
            onClick: () => {
              if (g === geracao.current) void consultarAgora(id, g, intervaloMs);
            },
          },
        });
        return;
      }
      if (g !== geracao.current) return;
      if (status.state === "pending") {
        pollTimer.current = setTimeout(() => {
          pollTimer.current = null;
          if (g === geracao.current) void consultarAgora(id, g, intervaloMs);
        }, intervaloMs);
        return;
      }
      if (status.state === "connected") {
        encerrar();
        setState({ phase: "connected", provider: status.provider ?? null });
        onConnectedRef.current();
        return;
      }
      terminar(status.state);
    },
    [encerrar, show, terminar],
  );

  const start = useCallback(
    function iniciarAgora() {
      // Clique duplo na mesma geração não repete; depois de Cancel o POST velho não trava o novo.
      if (postGen.current !== null && postGen.current === geracao.current) return;
      encerrar();
      const g = geracao.current;
      postGen.current = g;
      setState({ phase: "starting" });
      void (async () => {
        try {
          const code = (await apiSend<DeviceCodeStart>("POST", INICIO))!;
          if (g !== geracao.current) {
            // Cancelado enquanto o POST voava: o fluxo criado fica órfão no servidor.
            apagar(code.signin_id);
            return;
          }
          ativo.current = code.signin_id;
          setState({ phase: "waiting", code, opened: false });
          const intervaloMs = Math.max(1, Number(code.interval) || 5) * 1000;
          pollTimer.current = setTimeout(() => {
            pollTimer.current = null;
            if (g === geracao.current) void consultar(code.signin_id, g, intervaloMs);
          }, intervaloMs);
        } catch (e) {
          if (g !== geracao.current) return;
          setState({ phase: "closed" });
          if (e instanceof UnauthorizedError) return;
          const status = e instanceof ApiError ? e.status : 0;
          if (status === 409) show({ kind: "error", message: "Codex is set by an environment variable." });
          else if (status === 503)
            show({ kind: "error", message: "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server." });
          else show({ kind: "error", message: "Couldn't start sign-in", action: { label: "Retry", onClick: iniciarAgora } });
        } finally {
          if (postGen.current === g) postGen.current = null;
        }
      })();
    },
    [apagar, consultar, encerrar, show],
  );

  const markOpened = useCallback(
    () => setState((s) => ("code" in s ? { ...s, opened: true } : s)),
    [],
  );

  const cancel = useCallback(() => {
    const id = ativo.current;
    encerrar();
    if (id) apagar(id);
    setState({ phase: "closed" });
  }, [apagar, encerrar]);

  const close = useCallback(() => {
    encerrar();
    setState({ phase: "closed" });
  }, [encerrar]);

  // Contagem: ativa só em waiting; ao zerar, expira sem consultar de novo.
  const esperando = state.phase === "waiting" ? state.code.expires_at : null;
  useEffect(() => {
    if (esperando === null) return;
    const expira = Date.parse(esperando);
    const timer = setInterval(() => {
      if (Date.now() >= expira) terminar("expired");
    }, TICK_MS);
    return () => clearInterval(timer);
  }, [esperando, terminar]);

  // Ao desmontar com fluxo ativo, apaga no servidor e para tudo.
  useEffect(
    () => () => {
      const id = ativo.current;
      encerrar();
      if (id) apagar(id);
    },
    [apagar, encerrar],
  );

  return { state, start, markOpened, cancel, close };
}
