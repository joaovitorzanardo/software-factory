import { Button } from "../../components/Button";
import { LiveTimer } from "../../components/LiveTimer";
import type { LogTab } from "./types";
import styles from "./LogToolbar.module.css";

export type LogLive = {
  seconds: number;
  paused: boolean;
  newLines: number;
  autoScroll: boolean;
  onPause: () => void;
  onResume: () => void;
  onAutoScroll: (on: boolean) => void;
};

type Props = {
  tab: LogTab;
  counts: Record<LogTab, number>;
  onTab: (t: LogTab) => void;
  query: string;
  onQuery: (q: string) => void;
  live: LogLive | null;
  canCopy: boolean;
  onCopy: () => void;
  downloadHref: string | null;
};

const ABAS: Array<{ tab: LogTab; label: string }> = [
  { tab: "all", label: "All" },
  { tab: "info", label: "Info" },
  { tab: "error", label: "Error" },
];

// Barra do log (Figma 141:4204 pausada, controles ao vivo 136:2919): título, abas de nível, busca,
// controles ao vivo (só com `live`), Copy e Download.
export function LogToolbar({ tab, counts, onTab, query, onQuery, live, canCopy, onCopy, downloadHref }: Props) {
  return (
    <div className={styles.toolbar}>
      <span className={styles.title}>Logs</span>
      <div role="group" aria-label="Log level" className={styles.tabs}>
        {ABAS.map((a) => (
          <button
            key={a.tab}
            type="button"
            className={styles.tab}
            aria-pressed={tab === a.tab}
            data-alert={a.tab === "error" && counts.error > 0 ? "" : undefined}
            onClick={() => onTab(a.tab)}
          >
            {`${a.label} ${counts[a.tab]}`}
          </button>
        ))}
      </div>
      <span className={styles.spacer} />
      <input
        type="search"
        className={styles.search}
        aria-label="Filter logs"
        placeholder="Filter logs…"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
      />
      {live && (
        <div className={styles.stream}>
          {live.paused ? (
            <>
              <span className={styles.paused}>{`Paused · ${live.newLines} new lines`}</span>
              <Button size="small" onClick={live.onResume}>
                Resume
              </Button>
            </>
          ) : (
            <>
              <LiveTimer seconds={live.seconds} />
              <Button size="small" onClick={live.onPause}>
                ❚❚ Pause
              </Button>
            </>
          )}
          <label className={styles.auto}>
            <input
              type="checkbox"
              className={styles.check}
              checked={live.autoScroll}
              onChange={(e) => live.onAutoScroll(e.target.checked)}
            />
            Auto-scroll
          </label>
        </div>
      )}
      <button type="button" className={styles.action} disabled={!canCopy} onClick={onCopy}>
        Copy
      </button>
      {downloadHref && (
        <a className={styles.action} href={downloadHref} download>
          Download ⤓
        </a>
      )}
    </div>
  );
}
