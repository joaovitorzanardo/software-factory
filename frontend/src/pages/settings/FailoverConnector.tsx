import { useLayoutEffect, useRef, type MouseEvent } from "react";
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
  // Controle usado durante a gravação. Na troca, o conector muda de lugar no DOM e o foco cai no
  // body: ele volta para o controle até a gravação acabar. Nunca tira o foco de outro lugar.
  const usado = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const el = usado.current;
    if (!el) return;
    if (el.isConnected && (document.activeElement === null || document.activeElement === document.body)) el.focus();
    if (!busy) usado.current = null;
  });
  // Clique de mouse ou Enter/Espaço (que viram clique) em Swap ou no interruptor.
  const lembrar = (e: MouseEvent<HTMLElement>) => {
    const botao = e.target instanceof Element ? e.target.closest("button") : null;
    if (botao && document.activeElement === botao) usado.current = botao;
  };

  return (
    <div className={styles.connector} onClickCapture={lembrar}>
      <div className={styles.rail} aria-hidden="true">
        <span className={styles.railLine} />
        <span className={styles.arrow}>↓</span>
        <span className={styles.railLine} />
      </div>
      <div className={styles.swap}>
        <Button
          className={styles.swapButton}
          aria-disabled={busy || undefined}
          onClick={() => {
            if (!busy) onSwap();
          }}
        >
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
        <Toggle checked={failover} disabled={!failover && !connector.can_toggle} busy={busy} label={FAILOVER_LABEL} onChange={onToggle} />
        <span className={styles.state}>{failover ? "On" : "Off"}</span>
      </div>
    </div>
  );
}
