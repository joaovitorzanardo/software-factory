import { useToast } from "../../components/Toast";
import styles from "./CopyButton.module.css";

type CopyButtonProps = {
  value: string;
  /** aria-label, ex. "Copy code". */
  label: string;
  copiedMessage: string;
};

// Botão de copiar 30×30; o ícone são dois retângulos sobrepostos (Figma).
export function CopyButton({ value, label, copiedMessage }: CopyButtonProps) {
  const toast = useToast();

  async function copiar() {
    try {
      await navigator.clipboard.writeText(value);
      toast.show({ kind: "saved", message: copiedMessage });
    } catch {
      // Cobre clipboard indefinido (contexto inseguro) e permissão negada.
      toast.show({ kind: "error", message: "Couldn't copy" });
    }
  }

  return (
    <button type="button" className={styles.button} aria-label={label} onClick={copiar}>
      <span className={styles.back} aria-hidden="true" />
      <span className={styles.front} aria-hidden="true" />
    </button>
  );
}
