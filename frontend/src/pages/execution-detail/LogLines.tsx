import { memo, useLayoutEffect, useRef } from "react";
import { LiveDot } from "../../components/LiveDot";
import { formatClock } from "./detail";
import { levelTone } from "./log";
import type { LogLine } from "./types";
import styles from "./LogLines.module.css";

// Distância (px) até o fim a partir da qual rolar para cima conta como "saiu do fim".
const LIMITE_FIM = 24;

type Props = {
  lines: LogLine[];
  empty: string | null;
  live: boolean;
  autoScroll: boolean;
  onUserScrollUp: () => void;
};

// Lista de linhas do log (Figma 141:4203, linha RUN 141:4253).
export const LogLines = memo(function LogLines({ lines, empty, live, autoScroll, onUserScrollUp }: Props) {
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (autoScroll && el) el.scrollTop = el.scrollHeight;
  }, [lines, empty, autoScroll]);

  if (empty !== null) return <p className={styles.empty}>{empty}</p>;

  const ultima = lines.length - 1;
  return (
    <div
      ref={ref}
      role="log"
      tabIndex={0}
      aria-label="Session log"
      className={styles.list}
      onScroll={(e) => {
        const el = e.currentTarget;
        if (el.scrollHeight - el.scrollTop - el.clientHeight > LIMITE_FIM) onUserScrollUp();
      }}
    >
      {lines.map((l, i) => (
        <div key={i} className={styles.line}>
          <span className={styles.time}>{formatClock(l.ts, true)}</span>
          <span className={styles.level} data-tone={levelTone(l.level)}>
            {l.level}
          </span>
          <span className={styles.text}>
            {l.text}
            {live && i === ultima && l.level === "RUN" ? <LiveDot /> : null}
          </span>
        </div>
      ))}
    </div>
  );
});
