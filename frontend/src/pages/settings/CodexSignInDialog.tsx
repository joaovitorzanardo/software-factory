import { useEffect, useRef, useState } from "react";
import { Button, ExternalLinkButton } from "../../components/Button";
import { CopyButton } from "./CopyButton";
import styles from "./CodexSignInDialog.module.css";
import codexIcon from "./icons/codex.svg";
import { SignInDialog } from "./SignInDialog";
import { SignInStep } from "./SignInStep";
import { formatRemaining } from "./signin";
import { accountLine } from "./providerTexts";
import type { CodexSignIn } from "./useCodexSignIn";

type Props = {
  state: Exclude<CodexSignIn, { phase: "closed" }>;
  onOpened: () => void;
  onRestart: () => void;
  onCancel: () => void;
  onDone: () => void;
};

const TITULO = "Sign in with ChatGPT";
const DESCRICAO = "Connect Codex securely using your ChatGPT account.";

const ERROS = {
  expired: "This code expired.",
  denied: "Access was denied in the browser.",
  failed: "Sign-in failed.",
  lost: "This sign-in is no longer valid.",
} as const;

function Spinner() {
  return <span className={styles.spinner} aria-hidden="true" />;
}

// Diálogo do login do Codex por device code; um corpo por fase (Figma, telas de Settings).
export function CodexSignInDialog({
  state,
  onOpened,
  onRestart,
  onCancel,
  onDone,
}: Props) {
  const doneRef = useRef<HTMLButtonElement>(null);

  // Contagem regressiva: só enquanto espera a aprovação.
  const [now, setNow] = useState(() => new Date());
  const esperando = state.phase === "waiting";
  useEffect(() => {
    if (!esperando) return;
    setNow(new Date());
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, [esperando]);

  // O Dialog só foca ao abrir; ao conectar o corpo troca sem remontar, então o foco vai aqui.
  const conectado = state.phase === "connected";
  useEffect(() => {
    if (conectado) doneRef.current?.focus();
  }, [conectado]);

  const cancelar = <Button onClick={onCancel}>Cancel</Button>;

  if (state.phase === "connected") {
    const conta = state.provider ? accountLine(state.provider) : null;
    return (
      <SignInDialog
        logo={codexIcon}
        title={TITULO}
        description={DESCRICAO}
        onEscape={onDone}
        initialFocus={doneRef}
        footer={
          <Button ref={doneRef} className={styles.done} onClick={onDone}>
            Done
          </Button>
        }
      >
        <div className={styles.connected}>
          <span className={styles.check} aria-hidden="true">
            ✓
          </span>
          <div className={styles.connectedText}>
            <p className={styles.connectedTitle}>Codex connected</p>
            <p className={styles.connectedLine}>
              {conta ?? "Your ChatGPT account is ready to use with Codex."}
            </p>
          </div>
        </div>
      </SignInDialog>
    );
  }

  if (state.phase === "starting") {
    return (
      <SignInDialog
        logo={codexIcon}
        title={TITULO}
        description={DESCRICAO}
        onClose={onCancel}
        onEscape={onCancel}
        footer={cancelar}
      >
        <div className={styles.starting}>
          <Spinner />
          <span>Requesting a code…</span>
        </div>
      </SignInDialog>
    );
  }

  const { code, opened } = state;
  const terminal = state.phase !== "waiting";
  const rodape =
    state.phase === "waiting" ? (
      <>
        {cancelar}
        <ExternalLinkButton
          variant="primary"
          href={code.url}
          onClick={onOpened}
        >
          Open sign-in page
        </ExternalLinkButton>
      </>
    ) : (
      <>
        {cancelar}
        <Button variant="primary" onClick={onRestart}>
          {state.phase === "expired" || state.phase === "lost"
            ? "Get a new code"
            : "Try again"}
        </Button>
      </>
    );

  return (
    <SignInDialog
      logo={codexIcon}
      title={TITULO}
      description={DESCRICAO}
      onClose={onCancel}
      onEscape={onCancel}
      footer={rodape}
    >
      <div className={styles.body}>
        <div className={styles.steps}>
          <SignInStep number={1} done={opened} title="Open the sign-in page">
            <div className={styles.openRow}>
              <ExternalLinkButton
                variant="primary"
                href={code.url}
                onClick={onOpened}
              >
                Open sign-in page
              </ExternalLinkButton>
            </div>
            <div className={styles.urlRow}>
              <span className={styles.url}>{code.url}</span>
              <CopyButton
                value={code.url}
                label="Copy link"
                copiedMessage="Link copied"
              />
            </div>
          </SignInStep>
          <SignInStep number={2} done={false} title="Enter this code">
            <div className={styles.codeBox}>
              <span className={terminal ? styles.codeMuted : styles.code}>
                {code.user_code}
              </span>
              <CopyButton
                value={code.user_code}
                label="Copy code"
                copiedMessage="Code copied"
              />
            </div>
            {state.phase === "waiting" ? (
              <p className={styles.note}>
                Code expires in {formatRemaining(code.expires_at, now)}
              </p>
            ) : (
              <p className={`${styles.note} ${styles.danger}`} role="status">
                {ERROS[state.phase]}
              </p>
            )}
          </SignInStep>
        </div>
        {state.phase === "waiting" && (
          <div className={styles.waiting}>
            <Spinner />
            <span>Waiting for approval…</span>
          </div>
        )}
      </div>
    </SignInDialog>
  );
}
