import { useId, useState, type Ref } from "react";
import { Button } from "../../components/Button";
import { ConnectionAlert } from "./ConnectionAlert";
import { ManagePanel } from "./ManagePanel";
import { UNREADABLE } from "./texts";
import claudeIcon from "./icons/claude.svg";
import codexIcon from "./icons/codex.svg";
import styles from "./ProviderCard.module.css";
import { accountLine, testLine, usageLine, usagePercent } from "./providerTexts";
import type { Provider } from "./types";
import type { SaveKeyError } from "./useProviders";

const ICONS = { claude: claudeIcon, codex: codexIcon };
const LOGIN_LABEL = { claude: "Sign in with Claude", codex: "Sign in with ChatGPT" };
const STATUS_LABEL = { connected: "Connected", disconnected: "Not connected", expired: "Sign-in expired", test_failed: "Error" };
// Credencial recusada no teste é erro, não sessão vencida (decisão 4).
const statusLabel = (p: Provider) => (p.status === "expired" && p.status_reason === "test_rejected" ? "Error" : STATUS_LABEL[p.status]);
const ROLE_LABEL = { primary: "Primary", fallback: "Fallback" };

type Props = {
  provider: Provider;
  now: Date;
  testing: boolean;
  onTest: (p: Provider) => void;
  onSaveKey: (p: Provider, value: string) => Promise<SaveKeyError | null>;
  onDisconnect: (p: Provider) => void;
  onSignIn?: (p: Provider) => void;
  ref?: Ref<HTMLElement>;
};

// Card de provedor de IA (Figma 117:863). Só mostra máscara, conta exibível e nome da variável de ambiente.
// O `ref` vai na section, que aceita foco por script (o foco vai para ela depois de desconectar).
export function ProviderCard({ provider: p, now, testing, onTest, onSaveKey, onDisconnect, onSignIn, ref }: Props) {
  const [open, setOpen] = useState(false);
  const [editandoChave, setEditandoChave] = useState(false);
  const panelId = useId();
  const disconnected = p.status === "disconnected";
  const account = accountLine(p);
  const percent = usagePercent(p);

  return (
    <section ref={ref} className={styles.card} aria-label={p.label} data-status={p.status} tabIndex={-1}>
      <div className={styles.main}>
        <span className={styles.logo}>
          <img src={ICONS[p.id]} alt="" width={24} height={24} />
        </span>
        <div className={styles.body}>
          <div className={styles.head}>
            <h3 className={styles.name}>{p.label}</h3>
            {p.role && <span className={styles.role}>{ROLE_LABEL[p.role]}</span>}
            <span className={styles.status} data-status={p.status} data-tone={p.status === "expired" && p.status_reason === "test_rejected" ? "danger" : undefined}>
              <span className={styles.statusDot} aria-hidden="true" />
              {statusLabel(p)}
            </span>
          </div>
          {disconnected ? (
            <>
              <p className={`${styles.line} ${styles.intro}`}>{p.error ? UNREADABLE : `Connect your account to use ${p.label} for tasks.`}</p>
              <div className={styles.login}>
                <Button variant="primary" disabled={!onSignIn} onClick={() => onSignIn?.(p)}>
                  {LOGIN_LABEL[p.id]}
                </Button>
              </div>
            </>
          ) : (
            <>
              {account && <p className={`${styles.line} ${styles.account}`}>{account}</p>}
              <p className={styles.line}>{usageLine(p)}</p>
              {percent !== null && (
                <div
                  className={styles.track}
                  role="meter"
                  aria-label={`${p.label} 5-hour usage`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={percent}
                >
                  <div className={styles.fill} style={{ width: `${percent}%` }} />
                </div>
              )}
              <p className={`${styles.line} ${styles.test}`}>{testing ? "Testing connection…" : testLine(p, now)}</p>
            </>
          )}
        </div>
        {!disconnected && (
          <Button className={styles.manage} disabled={testing} aria-expanded={open} aria-controls={panelId} onClick={() => {
            setOpen(!open);
            if (open) setEditandoChave(false);
          }}>
            Manage{open && <span aria-hidden="true"> ^</span>}
          </Button>
        )}
      </div>
      {!disconnected && open && (
        <div className={styles.panel} id={panelId}>
          <ManagePanel
            provider={p}
            testing={testing}
            editingKey={editandoChave}
            onEditKey={setEditandoChave}
            onTest={() => onTest(p)}
            onSaveKey={(value) => onSaveKey(p, value)}
            onSignIn={onSignIn && (() => onSignIn(p))}
            onDisconnect={() => onDisconnect(p)}
          />
        </div>
      )}
      {!disconnected && (
        <div className={styles.alert}>
          <ConnectionAlert
            provider={p}
            now={now}
            busy={testing}
            onSignIn={onSignIn && (() => onSignIn(p))}
            onReplaceKey={() => {
              setOpen(true);
              setEditandoChave(true);
            }}
            onRetry={() => onTest(p)}
          />
        </div>
      )}
    </section>
  );
}
