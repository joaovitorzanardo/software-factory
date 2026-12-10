import { useState, type FormEvent } from "react";
import { useAuth } from "./AuthContext";
import styles from "./AuthNotice.module.css";

// Alert persistente no topo do conteúdo; não é falha da execução, então sem `danger`.
export function AuthNotice() {
  const { unauthorized, signIn } = useAuth();
  const [token, setToken] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  if (!unauthorized) return null;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setEnviando(true);
    const result = await signIn(token);
    setEnviando(false);
    if (result === "ok") {
      setToken("");
      setErro(null);
    } else {
      setErro(result === "invalid" ? "Invalid token." : "Could not reach the factory API.");
    }
  }

  return (
    <form className={styles.notice} onSubmit={enviar} role="alert">
      <h2 className={styles.title}>Sign in to the factory</h2>
      <p className={styles.body}>Paste the FACTORY_API_TOKEN from the server's .env.</p>
      <div className={styles.row}>
        <label className={styles.label}>
          <span>FACTORY_API_TOKEN</span>
          <input
            className={styles.input}
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoComplete="off"
          />
        </label>
        <button className={styles.button} type="submit" disabled={enviando || token === ""}>
          Sign in
        </button>
      </div>
      {erro && <p className={styles.error}>{erro}</p>}
    </form>
  );
}
