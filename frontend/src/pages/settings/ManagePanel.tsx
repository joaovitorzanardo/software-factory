import { useId, useState, type FormEvent } from "react";
import { Button } from "../../components/Button";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Select } from "../../components/Select";
import styles from "./ManagePanel.module.css";
import { accountLine, methodLabel } from "./providerTexts";
import type { Provider } from "./types";
import type { SaveKeyError } from "./useProviders";

export type ManagePanelProps = {
  provider: Provider;
  testing: boolean;
  // Controlado pelo card: o "Replace key" do Alert também abre o editor.
  editingKey: boolean;
  onEditKey: (open: boolean) => void;
  onTest: () => void;
  onSaveKey: (value: string) => Promise<SaveKeyError | null>;
  onSignIn?: () => void;
  onDisconnect: () => void;
};

const SAVE_ERRORS: Record<SaveKeyError, string> = {
  invalid: "Enter a valid API key.",
  env_managed: "This credential is managed by the environment.",
  no_master_key: "The server can't store credentials: FACTORY_CREDENTIALS_KEY isn't set.",
  failed: "Couldn't save the key. Try again.",
};

const NOTES = {
  account: "Uses your subscription. Credential actions apply immediately.",
  api_key: "Your key is stored securely. Credential updates apply immediately.",
};
const ENV_NOTE = "Reconnect and disconnect are unavailable while this credential is managed by the environment.";

// Campo da chave: o valor digitado só vive aqui (e no onSaveKey). Desmontar o campo descarta tudo.
function KeyField({ testing, onSaveKey, onClose }: { testing: boolean; onSaveKey: ManagePanelProps["onSaveKey"]; onClose: () => void }) {
  const id = useId();
  const erroId = useId();
  const [valor, setValor] = useState("");
  const [erro, setErro] = useState<SaveKeyError | null>(null);
  const [salvando, setSalvando] = useState(false);

  async function salvar(ev?: FormEvent) {
    ev?.preventDefault();
    if (valor === "" || salvando || testing) return;
    setSalvando(true);
    setErro(null);
    let resultado: SaveKeyError | null;
    try {
      resultado = await onSaveKey(valor);
    } catch {
      resultado = "failed";
    }
    setSalvando(false);
    if (resultado) {
      setErro(resultado);
      return;
    }
    setValor("");
    onClose();
  }

  return (
    <form className={styles.column} onSubmit={salvar}>
      <label className={styles.label} htmlFor={id}>
        API key
      </label>
      <input
        id={id}
        className={styles.input}
        type="password"
        autoComplete="off"
        placeholder="Paste your API key"
        value={valor}
        disabled={salvando || testing}
        aria-invalid={erro ? true : undefined}
        aria-describedby={erro ? erroId : undefined}
        onChange={(ev) => setValor(ev.target.value)}
      />
      {erro && (
        <p id={erroId} className={styles.error} role="alert">
          {SAVE_ERRORS[erro]}
        </p>
      )}
      <div className={styles.keyActions}>
        <Button type="submit" variant="primary" disabled={valor === "" || salvando || testing}>
          Save key
        </Button>
        <Button type="button" disabled={salvando} onClick={() => onClose()}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

// Conteúdo do painel "Manage" (Figma 117:910, 117:1182, 117:1045, 117:3387).
export function ManagePanel({ provider: p, testing, editingKey, onEditKey, onTest, onSaveKey, onSignIn, onDisconnect }: ManagePanelProps) {
  const [pedindoTroca, setPedindoTroca] = useState(false);
  const metodo = editingKey ? "api_key" : p.auth_method;
  const testar = (
    <Button disabled={testing} onClick={onTest}>
      {testing && <span className={styles.spinner} aria-hidden="true" />}
      {testing ? "Testing…" : "Test connection"}
    </Button>
  );

  if (p.managed_by_env) {
    const origem = p.env_var ? `Set by environment variable ${p.env_var}.` : "Set by an environment variable.";
    return (
      <div className={styles.panel}>
        <div className={styles.columns}>
          <div className={styles.column}>
            <span className={styles.label}>Authentication method</span>
            <div className={styles.box}>{methodLabel(p.auth_method)} · Environment</div>
          </div>
          <div className={styles.column}>
            <span className={styles.label}>Credential</span>
            <div className={`${styles.box} ${styles.boxSplit}`}>
              <span className={styles.mask}>{p.mask}</span>
              <span className={styles.readOnly}>Read only</span>
            </div>
          </div>
        </div>
        <p className={styles.env}>
          <span className={styles.infoIcon} aria-hidden="true" />
          {`${origem} Remove it from .env to manage it here.`}
        </p>
        <div className={styles.actions}>
          {testar}
          <Button disabled>{p.auth_method === "api_key" ? "Replace key" : "Reconnect"}</Button>
          <Button variant="danger" className={styles.disconnect} disabled>
            Disconnect
          </Button>
        </div>
        <p className={styles.note}>{ENV_NOTE}</p>
      </div>
    );
  }

  const trocar = (valor: string | null) => {
    if (valor === "api_key") {
      if (p.auth_method === "api_key") onEditKey(true);
      else setPedindoTroca(true);
    } else if (valor === "account") {
      if (p.auth_method !== "account") onSignIn?.();
      // Já é conta: voltar para ela descarta a troca em andamento (o login de uma API key segue pelo onSignIn).
      else if (editingKey) onEditKey(false);
    }
  };

  return (
    <div className={styles.panel}>
      <div className={styles.columns}>
        <div className={styles.column}>
          <div className={styles.select}>
            <Select
              variant="field"
              label="Authentication method"
              disabled={testing}
              value={metodo}
              onChange={trocar}
              options={[
                { value: "account", label: methodLabel("account"), disabled: !onSignIn },
                { value: "api_key", label: methodLabel("api_key") },
              ]}
            />
          </div>
        </div>
        {editingKey ? (
          <KeyField testing={testing} onSaveKey={onSaveKey} onClose={() => onEditKey(false)} />
        ) : (
          <div className={styles.column}>
            <span className={styles.label}>{p.auth_method === "api_key" ? "API key" : "Account"}</span>
            {p.auth_method === "api_key" ? (
              <div className={`${styles.box} ${styles.mask}`}>{p.mask}</div>
            ) : (
              <p className={styles.account}>{accountLine(p) ?? "Account connected"}</p>
            )}
          </div>
        )}
      </div>
      {metodo && <p className={styles.note}>{NOTES[metodo]}</p>}
      <div className={styles.actions}>
        {testar}
        {!editingKey &&
          (p.auth_method === "api_key" ? (
            <Button disabled={testing} onClick={() => onEditKey(true)}>
              Replace key
            </Button>
          ) : (
            <Button disabled={testing || !onSignIn} onClick={onSignIn}>
              Reconnect
            </Button>
          ))}
        <Button variant="danger" className={styles.disconnect} disabled={testing} onClick={onDisconnect}>
          Disconnect
        </Button>
      </div>
      <ConfirmDialog
        open={pedindoTroca}
        title="Switch to API key?"
        description={`This signs out ${p.account_display ?? "your account"}. Tasks will use your API key and be billed per token.`}
        confirmLabel="Switch to API key"
        tone="primary"
        onCancel={() => setPedindoTroca(false)}
        onConfirm={() => {
          setPedindoTroca(false);
          onEditKey(true);
        }}
      />
    </div>
  );
}
