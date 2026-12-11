import styles from "./Disclosure.module.css";

// Affordance de expandir a linha (Figma 206:5132): › fechado, ⌄ aberto.
export function Disclosure({ open, onToggle, label }: { open: boolean; onToggle: () => void; label: string }) {
  return (
    <button
      type="button"
      className={styles.disclosure}
      data-open={open}
      aria-expanded={open}
      aria-label={label}
      onClick={(e) => {
        e.stopPropagation();
        onToggle();
      }}
    >
      <span className={styles.chevron} aria-hidden="true" />
    </button>
  );
}
