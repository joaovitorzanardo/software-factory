import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { useToast } from "../../components/Toast";
import { countByTab, filterLines, linesToText } from "./log";
import { LogLines } from "./LogLines";
import { LogToolbar } from "./LogToolbar";
import type { LogTab } from "./types";
import { useSessionLog } from "./useSessionLog";
import styles from "./SessionLog.module.css";

type Props = { sessionKey: string; hasLog: boolean; durationS: number | null };

// Painel de log da sessão (Figma 141:4203): barra, Alert de erro e lista. Quem usa passa
// `key={sessionKey}` para que trocar de sessão zere aba, busca e pausa.
export function SessionLog({ sessionKey, hasLog, durationS }: Props) {
  const { lines, done, loaded, failed, retry } = useSessionLog(sessionKey, hasLog);
  const { show } = useToast();
  const [tab, setTab] = useState<LogTab>("all");
  const [query, setQuery] = useState("");
  // Tamanho da lista no momento da pausa; null = não pausado.
  const [frozen, setFrozen] = useState<number | null>(null);
  const [autoScroll, setAutoScroll] = useState(true);

  // Sessão terminou com o log pausado: solta a pausa, senão ficaria "Paused" sem botão de Resume.
  useEffect(() => {
    if (done && frozen != null) setFrozen(null);
  }, [done, frozen]);

  // Memoizados: a lista só muda de identidade quando há linha nova, senão o Auto-scroll do
  // LogLines rolaria até o fim a cada poll.
  const shown = useMemo(() => (frozen == null ? lines : lines.slice(0, frozen)), [lines, frozen]);
  const visible = useMemo(() => filterLines(shown, tab, query), [shown, tab, query]);
  const counts = useMemo(() => countByTab(shown), [shown]);
  const parouDeSeguir = useCallback(() => setAutoScroll(false), []);
  const newLines = lines.length - (frozen ?? lines.length);

  const live =
    loaded && !done
      ? {
          seconds: durationS ?? 0,
          paused: frozen != null,
          newLines,
          autoScroll,
          onPause: () => {
            setFrozen(lines.length);
            setAutoScroll(false);
          },
          onResume: () => {
            setFrozen(null);
            setAutoScroll(true);
          },
          onAutoScroll: setAutoScroll,
        }
      : null;

  let empty: string | null = null;
  if (!hasLog) empty = "No log recorded for this session.";
  else if (loaded && lines.length === 0) empty = "No log lines yet.";
  else if (shown.length > 0 && visible.length === 0) empty = "No lines match.";

  const copiar = async () => {
    const n = visible.length;
    try {
      await navigator.clipboard.writeText(linesToText(visible));
      show({ kind: "saved", message: n === 1 ? "Copied 1 line" : `Copied ${n} lines` });
    } catch {
      show({ kind: "error", message: "Couldn't copy" });
    }
  };

  return (
    <section aria-label="Logs" className={styles.panel}>
      <LogToolbar
        tab={tab}
        counts={counts}
        onTab={setTab}
        query={query}
        onQuery={setQuery}
        live={live}
        canCopy={hasLog && visible.length > 0}
        onCopy={() => void copiar()}
        downloadHref={hasLog ? `/api/sessions/${encodeURIComponent(sessionKey)}/log/download` : null}
      />
      <div className={styles.divider} />
      {failed && (
        <div className={styles.alert}>
          <Alert
            tone="danger"
            title="Couldn't load the log"
            description="The factory API didn't respond."
            action={
              <Button size="small" onClick={retry}>
                Retry
              </Button>
            }
          />
        </div>
      )}
      <LogLines
        lines={visible}
        empty={empty}
        live={!done}
        autoScroll={autoScroll}
        onUserScrollUp={parouDeSeguir}
      />
    </section>
  );
}
