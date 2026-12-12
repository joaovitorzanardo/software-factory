import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiSend, UnauthorizedError } from "../../api/client";
import { useToast } from "../../components/Toast";
import type { CodeResult, OAuthStart } from "./signin";
import type { Provider, TestResult } from "./types";

export type ClaudeSignInError =
  | "invalid_code" // fluxo segue: Reopen abre a mesma URL
  | "flow_ended" // expired, 404, failed genérico: Reopen refaz o POST
  | "env_managed"
  | "master_key_missing"
  | "token_rejected"
  | "token_empty";

type Aberto = {
  phase: "open";
  mode: "oauth" | "token";
  flow: OAuthStart | null; // null enquanto o POST voa
  flowEnded: boolean; // true depois de expired/404/failed
  opened: boolean; // passo 2 visível
  submitting: boolean;
  error: ClaudeSignInError | null;
};

export type ClaudeSignIn = { phase: "closed" } | Aberto | { phase: "connected"; provider: Provider | null };

const INICIO = "/api/providers/claude/signin";
const CREDENCIAL = "/api/providers/claude/credential";
const TESTE = "/api/providers/claude/test";
const ENV_MANAGED = "Claude Code is set by an environment variable.";
const SEM_CHAVE = "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server.";
const FALHA_CONECTAR = "Couldn't connect Claude Code";

const INICIAL: Aberto = {
  phase: "open",
  mode: "oauth",
  flow: null,
  flowEnded: false,
  opened: false,
  submitting: false,
  error: null,
};

// Código e token só passam pelos argumentos e pelo corpo da requisição: nunca vão para o estado.
export function useClaudeSignIn(onConnected: () => void): {
  state: ClaudeSignIn;
  start: () => void;
  markOpened: () => void;
  back: () => void;
  useToken: () => void;
  leaveToken: () => void;
  submitCode: (code: string) => void;
  submitToken: (token: string) => void;
  cancel: () => void;
  close: () => void;
} {
  const { show } = useToast();
  const [state, setState] = useState<ClaudeSignIn>({ phase: "closed" });
  const estado = useRef(state);
  estado.current = state;

  // `sessao` sobe a cada start/cancel/close e descarta a resposta do POST de início velho.
  // `envio` sobe também em back/useToken/leaveToken e descarta a resposta de código ou token velha.
  const sessao = useRef(0);
  const envio = useRef(0);
  const postGen = useRef<number | null>(null); // sessão com POST de início em voo: um por sessão
  const enviando = useRef(false); // um código ou token por vez
  const ativo = useRef<string | null>(null); // signin_id que o cancelar apaga
  const onConnectedRef = useRef(onConnected);
  onConnectedRef.current = onConnected;

  const apagar = useCallback((id: string) => {
    // Melhor esforço: o servidor expira o fluxo sozinho.
    apiSend("DELETE", `${INICIO}/${id}`).catch(() => {});
  }, []);

  const encerrar = useCallback(() => {
    sessao.current += 1;
    envio.current += 1;
    enviando.current = false;
    ativo.current = null;
  }, []);

  // Muda só o estado aberto; descarta o envio em voo.
  const mudar = useCallback((f: (s: Aberto) => Aberto) => {
    envio.current += 1;
    enviando.current = false;
    setState((s) => (s.phase === "open" ? f(s) : s));
  }, []);

  const conectar = useCallback(
    (provider: Provider | null) => {
      encerrar();
      setState({ phase: "connected", provider });
      onConnectedRef.current();
    },
    [encerrar],
  );

  // Fim do envio da geração `g`: devolve false se a resposta é velha.
  const concluir = useCallback((g: number, f: (s: Aberto) => Aberto) => {
    if (g !== envio.current) return false;
    enviando.current = false;
    setState((s) => (s.phase === "open" ? f({ ...s, submitting: false }) : s));
    return true;
  }, []);

  const start = useCallback(
    function iniciarAgora() {
      // Clique duplo na mesma sessão não repete; depois de Cancel o POST velho não trava o novo.
      if (postGen.current !== null && postGen.current === sessao.current) return;
      // Um fluxo anterior (Reopen depois de expirar) é substituído pelo POST novo no servidor.
      encerrar();
      const g = sessao.current;
      postGen.current = g;
      setState(INICIAL);
      void (async () => {
        try {
          const flow = (await apiSend<OAuthStart>("POST", INICIO))!;
          if (g !== sessao.current) {
            // Cancelado enquanto o POST voava: o fluxo criado fica órfão no servidor.
            apagar(flow.signin_id);
            return;
          }
          ativo.current = flow.signin_id;
          setState((s) => (s.phase === "open" ? { ...s, flow } : s));
        } catch (e) {
          if (g !== sessao.current) return;
          setState({ phase: "closed" });
          if (e instanceof UnauthorizedError) return; // o AuthNotice cuida
          const status = e instanceof ApiError ? e.status : 0;
          if (status === 409) show({ kind: "error", message: ENV_MANAGED });
          else if (status === 503) show({ kind: "error", message: SEM_CHAVE });
          else show({ kind: "error", message: "Couldn't start sign-in", action: { label: "Retry", onClick: iniciarAgora } });
        } finally {
          if (postGen.current === g) postGen.current = null;
        }
      })();
    },
    [apagar, encerrar, show],
  );

  const submitCode = useCallback(
    function enviarCodigo(bruto: string) {
      const s = estado.current;
      const code = bruto.trim();
      if (enviando.current || s.phase !== "open" || s.mode !== "oauth" || !s.flow || !code) return;
      const id = s.flow.signin_id;
      const g = envio.current;
      const sess = sessao.current;
      enviando.current = true;
      setState((a) => (a.phase === "open" ? { ...a, submitting: true, error: null } : a));
      void (async () => {
        let res: CodeResult;
        try {
          res = (await apiSend<CodeResult>("POST", `${INICIO}/${id}/code`, { code }))!;
        } catch (e) {
          if (e instanceof UnauthorizedError) return void concluir(g, (a) => a);
          const status = e instanceof ApiError ? e.status : 0;
          if (status === 400 || status === 422) return void concluir(g, (a) => ({ ...a, error: "invalid_code" }));
          if (status === 404) return void concluir(g, (a) => ({ ...a, error: "flow_ended", flowEnded: true }));
          // 502, rede etc.: o código fica só na closure do Retry.
          if (!concluir(g, (a) => ({ ...a, error: null }))) return;
          show({
            kind: "error",
            message: FALHA_CONECTAR,
            action: {
              label: "Retry",
              onClick: () => {
                if (sess === sessao.current) enviarCodigo(code);
              },
            },
          });
          return;
        }
        if (g !== envio.current) return;
        if (res.state === "connected") return conectar(res.provider ?? null);
        let erro: ClaudeSignInError = "invalid_code";
        let fim = false;
        if (res.state === "expired") [erro, fim] = ["flow_ended", true];
        else if (res.state === "failed") {
          fim = true;
          erro = res.error === "env_managed" || res.error === "master_key_missing" ? res.error : "flow_ended";
        }
        concluir(g, (a) => ({ ...a, error: erro, flowEnded: a.flowEnded || fim }));
      })();
    },
    [concluir, conectar, show],
  );

  const submitToken = useCallback(
    function enviarToken(bruto: string) {
      const s = estado.current;
      const value = bruto.trim();
      if (enviando.current || s.phase !== "open" || s.mode !== "token" || !value) return;
      const g = envio.current;
      const sess = sessao.current;
      enviando.current = true;
      setState((a) => (a.phase === "open" ? { ...a, submitting: true, error: null } : a));
      void (async () => {
        let provider: Provider | null;
        try {
          provider = await apiSend<Provider>("PUT", CREDENCIAL, { kind: "account", value });
        } catch (e) {
          if (e instanceof UnauthorizedError) return void concluir(g, (a) => a);
          const status = e instanceof ApiError ? e.status : 0;
          if (status === 409) return void concluir(g, (a) => ({ ...a, error: "env_managed" }));
          if (status === 503) return void concluir(g, (a) => ({ ...a, error: "master_key_missing" }));
          if (status === 422) return void concluir(g, (a) => ({ ...a, error: "token_empty" }));
          if (!concluir(g, (a) => ({ ...a, error: null }))) return;
          show({
            kind: "error",
            message: FALHA_CONECTAR,
            action: {
              label: "Retry",
              onClick: () => {
                if (sess === sessao.current) enviarToken(value);
              },
            },
          });
          return;
        }
        // O PUT não valida o token: só o teste diz se ele presta.
        let teste: TestResult | null = null;
        try {
          teste = await apiSend<TestResult>("POST", TESTE);
        } catch {
          teste = null; // rede: a credencial ficou gravada e o card mostra o estado
        }
        if (g !== envio.current) return;
        if (teste?.auth_error) {
          apiSend("DELETE", CREDENCIAL).catch(() => {});
          return void concluir(g, (a) => ({ ...a, error: "token_rejected" }));
        }
        const id = ativo.current;
        if (id) apagar(id); // o fluxo OAuth que sobrou não serve mais
        conectar(provider);
      })();
    },
    [apagar, concluir, conectar, show],
  );

  const markOpened = useCallback(() => mudar((s) => ({ ...s, opened: true })), [mudar]);
  // Com o fluxo encerrado, voltar ao passo 1 pede uma URL nova: a antiga não serve mais.
  const fluxoEncerrado = () => estado.current.phase === "open" && estado.current.flowEnded;
  const back = useCallback(() => {
    if (fluxoEncerrado()) return start();
    mudar((s) => ({ ...s, opened: false, error: null, submitting: false }));
  }, [mudar, start]);
  const useToken = useCallback(() => mudar((s) => ({ ...s, mode: "token", error: null, submitting: false })), [mudar]);
  const leaveToken = useCallback(() => {
    if (fluxoEncerrado()) return start();
    mudar((s) => ({ ...s, mode: "oauth", error: null, submitting: false }));
  }, [mudar, start]);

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

  // Ao desmontar com fluxo ativo, apaga no servidor e descarta o que estiver em voo.
  useEffect(
    () => () => {
      const id = ativo.current;
      encerrar();
      if (id) apagar(id);
    },
    [apagar, encerrar],
  );

  return { state, start, markOpened, back, useToken, leaveToken, submitCode, submitToken, cancel, close };
}
