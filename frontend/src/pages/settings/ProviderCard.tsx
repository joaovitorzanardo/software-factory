import { useId, useState, type Ref } from "react";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import claudeIcon from "./icons/claude.svg";
import codexIcon from "./icons/codex.svg";
import styles from "./ProviderCard.module.css";
import { accountLine, testLine, usageLine, usagePercent } from "./providerTexts";
import type { Provider } from "./types";

const ICONS = { claude: claudeIcon, codex: codexIcon };
const LOGIN_LABEL = { claude: "Sign in with Claude", codex: "Sign in with ChatGPT" };
const STATUS_LABEL = { connected: "Connected", disconnected: "Not connected", expired: "Sign-in expired", test_failed: "Error" };
const ROLE_LABEL = { primary: "Primary", fallback: "Fallback" };
const UNREADABLE = "The saved credential can't be read. Check FACTORY_CREDENTIALS_KEY on the server.";

type Props = { provider: Provider; now: Date; onDisconnect: (p: Provider) => void; onSignIn?: (p: Provider) => void; ref?: Ref<HTMLElement> };

// Card de provedor de IA (Figma 117:863). Só mostra máscara, conta exibível e nome da variável de ambiente.
// O `ref` vai na section, que aceita foco por script (o foco vai para ela depois de desconectar).
export function ProviderCard({ provider: p, now, onDisconnect, onSignIn, ref }: Props) {
  const [open, setOpen] = useState(false);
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
            <span className={styles.status} data-status={p.status}>
              <span className={styles.statusDot} aria-hidden="true" />
              {STATUS_LABEL[p.status]}
            </span>
          </div>
          {disconnected ? (
            <>
              <p className={`${styles.line} ${styles.intro}`}>{p.error ? UNREADABLE : `Connect your account to use ${p.label} for tasks.`}</p>
              <div className={styles.login}>
                <Button variant="primary" disabled={!(p.id === "codex" && onSignIn)} onClick={() => onSignIn?.(p)}>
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
              <p className={`${styles.line} ${styles.test}`}>{testLine(p, now)}</p>
            </>
          )}
        </div>
        {!disconnected && (
          <Button className={styles.manage} aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}>
            Manage{open && <span aria-hidden="true"> ^</span>}
          </Button>
        )}
      </div>
      {!disconnected && open && (
        <div className={styles.panel} id={panelId}>
          {p.managed_by_env && (
            <Alert
              tone="info"
              title={`Set by environment variable ${p.env_var ?? ""}. Remove it from .env to manage it here.`}
            />
          )}
          <div className={styles.actions}>
            <Button variant="danger" disabled={p.managed_by_env} onClick={() => onDisconnect(p)}>
              Disconnect
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
