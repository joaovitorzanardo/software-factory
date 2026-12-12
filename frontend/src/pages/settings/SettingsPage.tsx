import { useEffect, useRef, useState, type RefObject } from "react";
import { UnauthorizedError } from "../../api/client";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ClaudeSignInDialog } from "./ClaudeSignInDialog";
import { CodexSignInDialog } from "./CodexSignInDialog";
import { FailoverConnector } from "./FailoverConnector";
import { ProviderCard } from "./ProviderCard";
import { resumesLine } from "./providerTexts";
import styles from "./SettingsPage.module.css";
import type { Provider, ProviderId, ProvidersResponse } from "./types";
import { useClaudeSignIn } from "./useClaudeSignIn";
import { useCodexSignIn } from "./useCodexSignIn";
import { useProviders, type SaveKeyError } from "./useProviders";

// Cópia do que o diálogo mostra: o polling não troca o texto com ele aberto.
type Desconexao = Pick<Provider, "id" | "label"> & { texto: string };

// Tela AI providers (Figma 117:791), a única aba de Settings por enquanto.
export function SettingsPage() {
  const { data, error, reload, saving, swapOrder, setFailover, disconnect, testing, testConnection, saveApiKey } = useProviders();
  const signin = useCodexSignIn(reload);
  const claude = useClaudeSignIn(reload);
  const [desconexao, setDesconexao] = useState<Desconexao | null>(null);
  const [desconectando, setDesconectando] = useState(false);
  // Card que recebe o foco depois de desconectar: o painel com o botão Disconnect some no reload.
  const cardsRef = useRef<Partial<Record<ProviderId, HTMLElement | null>>>({});
  const [focarCard, setFocarCard] = useState<{ id: ProviderId } | null>(null);
  // Roda depois de o diálogo fechar e devolver o foco ao botão, que ainda existe até o reload.
  useEffect(() => {
    if (focarCard) cardsRef.current[focarCard.id]?.focus();
  }, [focarCard]);

  async function confirmar(alvo: Desconexao) {
    setDesconectando(true);
    const desconectou = await disconnect(alvo);
    setDesconectando(false);
    setDesconexao(null);
    if (desconectou) setFocarCard({ id: alvo.id });
  }

  return (
    <>
      <header className={styles.header}>
        <h1 className={styles.title}>AI providers</h1>
        <p className={styles.subtitle}>Choose the providers that run your tasks and manage their connections.</p>
      </header>
      <nav className={styles.tabs} aria-label="Settings">
        <span className={styles.tab} aria-disabled="true">
          General
        </span>
        <span className={styles.tab} aria-current="page">
          AI providers
        </span>
        <span className={styles.tab} aria-disabled="true">
          Integrations
        </span>
      </nav>
      <div className={styles.body}>
        <h2 className={styles.heading}>Task providers</h2>
        {data ? (
          <Providers
            data={data}
            busy={saving}
            testing={testing}
            onTest={testConnection}
            onSaveKey={saveApiKey}
            cardsRef={cardsRef}
            onSwap={swapOrder}
            onToggle={setFailover}
            onSignIn={(p) => (p.id === "codex" ? signin.start() : claude.start())}
            onDisconnect={(p) => setDesconexao({ id: p.id, label: p.label, texto: p.disconnect_impact?.text ?? "" })}
          />
        ) : error === null ? (
          <p className={styles.loading} role="status">
            Loading providers…
          </p>
        ) : (
          // O 401 é do AuthNotice.
          !(error instanceof UnauthorizedError) && (
            <Alert tone="danger" title="Couldn't load providers" action={<Button onClick={reload}>Try again</Button>} />
          )
        )}
      </div>
      {signin.state.phase !== "closed" && (
        <CodexSignInDialog
          state={signin.state}
          onOpened={signin.markOpened}
          onRestart={signin.start}
          onCancel={signin.cancel}
          onDone={() => {
            signin.close();
            // O botão que abriu o diálogo some com o card Connected: o foco vai para o card.
            setFocarCard({ id: "codex" });
          }}
        />
      )}
      {claude.state.phase !== "closed" && (
        <ClaudeSignInDialog
          state={claude.state}
          onStart={claude.start}
          onOpened={claude.markOpened}
          onBack={claude.back}
          onUseToken={claude.useToken}
          onLeaveToken={claude.leaveToken}
          onSubmitCode={claude.submitCode}
          onSubmitToken={claude.submitToken}
          onCancel={claude.cancel}
          onDone={() => {
            claude.close();
            setFocarCard({ id: "claude" });
          }}
        />
      )}
      {desconexao && (
        <ConfirmDialog
          open
          title="Disconnect provider"
          description={desconexao.texto}
          confirmLabel="Disconnect"
          tone="danger"
          busy={desconectando}
          onConfirm={() => void confirmar(desconexao)}
          onCancel={() => setDesconexao(null)}
        />
      )}
    </>
  );
}

type ProvidersProps = {
  data: ProvidersResponse;
  busy: boolean;
  testing: ReadonlySet<ProviderId>;
  onTest: (p: Provider) => void;
  onSaveKey: (p: Provider, value: string) => Promise<SaveKeyError | null>;
  cardsRef: RefObject<Partial<Record<ProviderId, HTMLElement | null>>>;
  onSwap: () => void;
  onToggle: (on: boolean) => void;
  onDisconnect: (p: Provider) => void;
  onSignIn: (p: Provider) => void;
};

// Primário, conector e o outro provedor. O outro aparece mesmo sem ser fallback.
function Providers({ data, busy, testing, onTest, onSaveKey, cardsRef, onSwap, onToggle, onDisconnect, onSignIn }: ProvidersProps) {
  const { config, tasks, connector, providers } = data;
  const now = new Date();
  const resumes = tasks.state === "paused" ? resumesLine(tasks.resumes_at, now) : null;
  const primario = providers.filter((p) => p.id === config.primary);
  const outros = providers.filter((p) => p.id !== config.primary);
  // A chave por id faz o card mudar de lugar na troca sem perder o painel aberto.
  const card = (p: Provider) => (
    <ProviderCard
      key={p.id}
      ref={(el) => {
        cardsRef.current[p.id] = el;
      }}
      provider={p}
      now={now}
      testing={testing.has(p.id)}
      onTest={onTest}
      onSaveKey={onSaveKey}
      onDisconnect={onDisconnect}
      onSignIn={onSignIn}
    />
  );

  return (
    <>
      <p className={styles.tasks} data-state={tasks.state}>
        {resumes ? `${tasks.text} ${resumes}` : tasks.text}
      </p>
      {[
        ...primario.map(card),
        primario.some((p) => p.status === "disconnected") && (
          <p key="aviso" className={styles.notice}>
            Primary provider isn't connected.
          </p>
        ),
        <FailoverConnector key="conector" connector={connector} failover={config.failover} busy={busy} onSwap={onSwap} onToggle={onToggle} />,
        ...outros.map(card),
      ]}
    </>
  );
}
