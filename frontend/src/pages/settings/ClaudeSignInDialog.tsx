import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button, ExternalLinkButton } from "../../components/Button";
import styles from "./ClaudeSignInDialog.module.css";
import claudeIcon from "./icons/claude.svg";
import { accountLine } from "./providerTexts";
import { DoneButton, SignInConnected, SignInDialog, Spinner } from "./SignInDialog";
import { SignInStep } from "./SignInStep";
import type { ClaudeSignIn, ClaudeSignInError } from "./useClaudeSignIn";

type Props = {
  state: Exclude<ClaudeSignIn, { phase: "closed" }>;
  onStart: () => void;
  onOpened: () => void;
  onBack: () => void;
  onUseToken: () => void;
  onLeaveToken: () => void;
  onSubmitCode: (code: string) => void;
  onSubmitToken: (token: string) => void;
  onCancel: () => void;
  onDone: () => void;
};

const TITULO = "Sign in with Claude";
const DESCRICAO = "Use your Claude subscription to connect Claude Code.";
const CODIGO = "Paste authentication code";
const TOKEN = "Paste the token from `claude setup-token`";
const INVALID_CODE = "This code is invalid or expired. Reopen the sign-in page to get a new one.";

const ERROS: Record<ClaudeSignInError, ReactNode> = {
  invalid_code: INVALID_CODE,
  flow_ended: INVALID_CODE,
  env_managed: "Claude Code is set by an environment variable.",
  master_key_missing: "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server.",
  token_rejected: "This token was rejected. Run `claude setup-token` to get a new one.",
  token_empty: "Paste a token to connect.",
};

// Diálogo do login do Claude: código colado (OAuth) ou token de `claude setup-token` (Figma, seção "Claude — login").
// O valor do campo só sai daqui pelos callbacks de envio; nunca vira texto na tela.
export function ClaudeSignInDialog({
  state,
  onStart,
  onOpened,
  onBack,
  onUseToken,
  onLeaveToken,
  onSubmitCode,
  onSubmitToken,
  onCancel,
  onDone,
}: Props) {
  const doneRef = useRef<HTMLButtonElement>(null);
  const openRef = useRef<HTMLAnchorElement>(null);
  const campoRef = useRef<HTMLInputElement>(null);

  // Etapa visível; o campo zera ao mudar de etapa e o foco vai para o alvo dela.
  const etapa =
    state.phase === "connected"
      ? "connected"
      : state.mode === "token"
        ? "token"
        : state.opened
          ? "code"
          : state.flow
            ? "open"
            : "starting";
  const [campo, setCampo] = useState({ etapa, valor: "" });
  if (campo.etapa !== etapa) setCampo({ etapa, valor: "" });
  const valor = campo.etapa === etapa ? campo.valor : "";

  // O Dialog só foca ao abrir; o corpo troca sem remontar, então o foco é movido aqui.
  useEffect(() => {
    if (etapa === "connected") doneRef.current?.focus();
    else if (etapa === "open") openRef.current?.focus();
    else if (etapa === "code" || etapa === "token") campoRef.current?.focus();
  }, [etapa]);

  if (state.phase === "connected") {
    const conta = state.provider ? accountLine(state.provider) : null;
    return (
      <SignInDialog
        logo={claudeIcon}
        title={TITULO}
        description={DESCRICAO}
        onEscape={onDone}
        initialFocus={doneRef}
        footer={<DoneButton ref={doneRef} onClick={onDone} />}
      >
        <SignInConnected title="Claude Code connected" line={conta ?? "Your Claude account is ready to use with Claude Code."} />
      </SignInDialog>
    );
  }

  const { mode, flow, opened, submitting, error } = state;
  const pronto = valor.trim() !== "" && !submitting;
  const enviar = () => {
    if (!pronto) return;
    if (mode === "token") onSubmitToken(valor);
    else onSubmitCode(valor);
  };

  const connect = (
    <Button variant="primary" className={styles.connect} disabled={!pronto} aria-busy={submitting} onClick={enviar}>
      {submitting && <Spinner />}
      Connect
    </Button>
  );

  const erro = error && (
    <p className={styles.error} role="alert">
      {ERROS[error]}
    </p>
  );

  const entrada = (rotulo: string) => (
    <input
      ref={campoRef}
      className={styles.input}
      type="password"
      autoComplete="off"
      spellCheck={false}
      aria-label={rotulo}
      placeholder={rotulo}
      aria-invalid={error ? true : undefined}
      value={valor}
      onChange={(e) => setCampo({ etapa, valor: e.target.value })}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          enviar();
        }
      }}
    />
  );

  if (mode === "token") {
    return (
      <SignInDialog
        logo={claudeIcon}
        title={TITULO}
        description={DESCRICAO}
        onClose={onCancel}
        onEscape={onCancel}
        footer={
          <>
            <Button onClick={onLeaveToken}>Back</Button>
            {connect}
          </>
        }
      >
        <div className={styles.body}>
          <SignInStep number={1} done={false} highlight title="Paste a token">
            <div className={styles.field}>
              {entrada(TOKEN)}
              {erro}
              <p className={styles.note}>
                Run <code className={styles.command}>claude setup-token</code> in a terminal to get a token.
              </p>
            </div>
          </SignInStep>
        </div>
      </SignInDialog>
    );
  }

  const cancelar = <Button onClick={onCancel}>Cancel</Button>;
  const reabrir = error === "invalid_code" || error === "flow_ended";

  return (
    <SignInDialog
      logo={claudeIcon}
      title={TITULO}
      description={DESCRICAO}
      onClose={onCancel}
      onEscape={onCancel}
      footer={
        opened ? (
          <>
            {cancelar}
            {connect}
          </>
        ) : (
          <>
            {cancelar}
            {flow ? (
              <ExternalLinkButton ref={openRef} variant="primary" href={flow.url} onClick={onOpened}>
                Open Claude sign-in
              </ExternalLinkButton>
            ) : (
              <Button variant="primary" disabled>
                {"Open Claude sign-in  ↗"}
              </Button>
            )}
          </>
        )
      }
    >
      <div className={styles.body}>
        <div className={styles.step1}>
          <SignInStep
            number={1}
            done={opened}
            highlight
            title="Sign in to Claude"
            action={
              opened && (
                <Button variant="ghost" size="small" className={styles.edit} onClick={onBack}>
                  Edit
                </Button>
              )
            }
          >
            <p className={styles.text}>
              {opened
                ? "Sign-in page opened. Return with your code."
                : "A new tab opens. Come back here with the code shown after signing in."}
            </p>
          </SignInStep>
        </div>
        <SignInStep number={2} done={false} title="Paste the code">
          {opened ? (
            <div className={styles.field}>
              {entrada(CODIGO)}
              {erro}
              {!error && <p className={styles.note}>Your code is used once to securely connect your account.</p>}
              <div className={styles.links}>
                <Button variant="ghost" size="small" onClick={onBack}>
                  Back
                </Button>
                {reabrir &&
                  (state.flowEnded || !flow ? (
                    <Button variant="ghost" size="small" onClick={onStart}>
                      Reopen sign-in page
                    </Button>
                  ) : (
                    <ExternalLinkButton variant="ghost" size="small" arrow={false} href={flow.url} onClick={onOpened}>
                      Reopen sign-in page
                    </ExternalLinkButton>
                  ))}
              </div>
            </div>
          ) : (
            <p className={styles.text}>Paste the code here to connect your account.</p>
          )}
        </SignInStep>
        {!opened && (
          <div className={styles.tokenLink}>
            <Button variant="ghost" size="small" onClick={onUseToken}>
              I already have a token — paste it
            </Button>
          </div>
        )}
      </div>
    </SignInDialog>
  );
}
