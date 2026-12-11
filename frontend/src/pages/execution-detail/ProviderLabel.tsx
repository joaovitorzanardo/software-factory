import claudeIcon from "./icons/claude.svg";
import codexIcon from "./icons/codex.svg";
import { providerName } from "./detail";
import styles from "./ProviderLabel.module.css";

const ICONS: Record<string, string> = { claude: claudeIcon, codex: codexIcon };

// Ícone de 12 px + nome do provedor. Provedor desconhecido mostra só o nome; `iconOnly` esconde o nome
// visualmente mas o mantém no aria-label.
export function ProviderLabel({ provider, iconOnly = false }: { provider: string | null; iconOnly?: boolean }) {
  const nome = providerName(provider);
  const icone = provider != null && Object.hasOwn(ICONS, provider) ? ICONS[provider] : null;
  if (iconOnly && icone) {
    return (
      <span className={styles.label} role="img" aria-label={nome}>
        <img className={styles.icon} src={icone} alt="" width={12} height={12} />
      </span>
    );
  }
  return (
    <span className={styles.label}>
      {icone && <img className={styles.icon} src={icone} alt="" width={12} height={12} />}
      {nome}
    </span>
  );
}
