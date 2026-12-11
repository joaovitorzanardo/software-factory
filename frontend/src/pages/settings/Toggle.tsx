import styles from "./FailoverConnector.module.css";

type Props = { checked: boolean; disabled?: boolean; busy?: boolean; label: string; onChange: (on: boolean) => void };

// Interruptor (Figma 117:850): só aparece no conector de failover.
// `busy` é aria-disabled: parece desabilitado e ignora o clique, mas não solta o foco como `disabled`.
export function Toggle({ checked, disabled = false, busy = false, label, onChange }: Props) {
  return (
    <button
      type="button"
      role="switch"
      className={styles.toggle}
      aria-checked={checked}
      aria-label={label}
      aria-disabled={busy || undefined}
      disabled={disabled}
      onClick={() => {
        if (!busy) onChange(!checked);
      }}
    >
      <span className={styles.knob} />
    </button>
  );
}
