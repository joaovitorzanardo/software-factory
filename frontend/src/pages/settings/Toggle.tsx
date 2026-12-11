import styles from "./FailoverConnector.module.css";

type Props = { checked: boolean; disabled?: boolean; label: string; onChange: (on: boolean) => void };

// Interruptor (Figma 117:850): só aparece no conector de failover.
export function Toggle({ checked, disabled = false, label, onChange }: Props) {
  return (
    <button
      type="button"
      role="switch"
      className={styles.toggle}
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      <span className={styles.knob} />
    </button>
  );
}
