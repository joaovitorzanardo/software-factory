import { Button } from "../../components/Button";
import styles from "./FailoverConnector.module.css";
import { Toggle } from "./Toggle";
import type { ProvidersResponse } from "./types";

const FAILOVER_LABEL = "Automatic failover";

type Props = {
  connector: ProvidersResponse["connector"];
  failover: boolean;
  busy: boolean;
  onSwap: () => void;
  onToggle: (on: boolean) => void;
};

// Ligação entre o primário e o outro provedor (Figma 117:850). Título e detalhe vêm da API.
export function FailoverConnector({ connector, failover, busy, onSwap, onToggle }: Props) {
  return (
    <div className={styles.connector}>
      <div className={styles.rail} aria-hidden="true">
        <span className={styles.railLine} />
        <span className={styles.arrow}>↓</span>
        <span className={styles.railLine} />
      </div>
      <div className={styles.swap}>
        <Button className={styles.swapButton} disabled={busy} onClick={onSwap}>
          <span aria-hidden="true">{"⇅  "}</span>Swap order
        </Button>
      </div>
      <div className={styles.texts}>
        <p className={styles.title}>{connector.title}</p>
        <p className={styles.detail}>{connector.detail}</p>
      </div>
      <div className={styles.failover}>
        <span className={styles.label}>{FAILOVER_LABEL}</span>
        {/* Desligar nunca é bloqueado: só ligar exige o outro provedor, mesmo que a API mande can_toggle falso. */}
        <Toggle checked={failover} disabled={busy || (!failover && !connector.can_toggle)} label={FAILOVER_LABEL} onChange={onToggle} />
        <span className={styles.state}>{failover ? "On" : "Off"}</span>
      </div>
    </div>
  );
}
