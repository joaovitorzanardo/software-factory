import { useEffect, useState } from "react";
import { LiveDot } from "./LiveDot";
import styles from "./LiveTimer.module.css";

// Formata segundos como m:ss, ou h:mm:ss a partir de uma hora.
export function formatElapsed(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

type Relogio = { seconds: number; desde: number; agora: number };

// Tempo da sessão em andamento (Figma 120:2211). `seconds` é o valor da API na carga; o decorrido
// vem do relógio capturado quando `seconds` muda, não da contagem de ticks, para continuar certo
// em aba com timers atrasados.
export function LiveTimer({ seconds }: { seconds: number }) {
  const [relogio, setRelogio] = useState<Relogio>(() => {
    const t = Date.now();
    return { seconds, desde: t, agora: t };
  });

  // Troca de `seconds`: reinicia durante o render, para nunca mostrar o valor antigo.
  let atual = relogio;
  if (relogio.seconds !== seconds) {
    const t = Date.now();
    atual = { seconds, desde: t, agora: t };
    setRelogio(atual);
  }

  useEffect(() => {
    const id = setInterval(() => setRelogio((r) => ({ ...r, agora: Date.now() })), 1000);
    return () => clearInterval(id);
  }, [seconds]);

  const decorrido = atual.seconds + Math.floor((atual.agora - atual.desde) / 1000);
  return (
    <span className={styles.timer}>
      <LiveDot />
      <span className={styles.time}>{formatElapsed(decorrido)}</span>
    </span>
  );
}
