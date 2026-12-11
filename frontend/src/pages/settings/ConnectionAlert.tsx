import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { connectionAlert } from "./providerTexts";
import type { Provider } from "./types";

type ConnectionAlertProps = {
  provider: Provider;
  now: Date;
  busy: boolean;
  onSignIn?: () => void;
  onReplaceKey: () => void;
  onRetry: () => void;
};

// Aviso persistente no pé do card: sessão expirada ou teste que falhou. Sem aviso, não renderiza nada.
export function ConnectionAlert({ provider, now, busy, onSignIn, onReplaceKey, onRetry }: ConnectionAlertProps) {
  const notice = connectionAlert(provider, now);
  if (!notice) return null;
  const action = (notice.signIn || notice.replaceKey || notice.retry) && (
    <>
      {notice.signIn && (
        <Button variant="secondary" disabled={!onSignIn} onClick={onSignIn}>Sign in again</Button>
      )}
      {notice.replaceKey && (
        <Button variant="secondary" disabled={busy} onClick={onReplaceKey}>Replace key</Button>
      )}
      {notice.retry && (
        <Button variant="ghost" disabled={busy} onClick={onRetry}>Retry</Button>
      )}
    </>
  );
  return <Alert tone={notice.tone} title={notice.title} description={notice.description ?? undefined} action={action || undefined} />;
}
