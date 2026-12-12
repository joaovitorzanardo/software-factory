import { formatClock } from "./detail";
import type { LogLine, LogTab } from "./types";

// ERROR vai para a aba Error; o resto (INFO, RUN, WARN, desconhecido) para Info,
// assim All = Info + Error sempre.
export function tabOf(level: string): "info" | "error" {
  return level === "ERROR" ? "error" : "info";
}

export function countByTab(lines: LogLine[]): Record<LogTab, number> {
  const error = lines.filter((l) => tabOf(l.level) === "error").length;
  return { all: lines.length, info: lines.length - error, error };
}

// Aba + busca por substring em `text`, sem diferenciar maiúsculas, ignorando espaços nas pontas.
export function filterLines(lines: LogLine[], tab: LogTab, query: string): LogLine[] {
  const q = query.trim().toLowerCase();
  return lines.filter(
    (l) => (tab === "all" || tabOf(l.level) === tab) && (q === "" || l.text.toLowerCase().includes(q)),
  );
}

export function levelTone(level: string): "success" | "attention" | "danger" | "running" | "neutral" {
  switch (level) {
    case "INFO":
      return "success";
    case "WARN":
      return "attention";
    case "ERROR":
      return "danger";
    case "RUN":
      return "running";
    default:
      return "neutral";
  }
}

export function formatLogLine(line: LogLine): string {
  return `${formatClock(line.ts, true)} ${line.level} ${line.text}`;
}

export function linesToText(lines: LogLine[]): string {
  return lines.map(formatLogLine).join("\n");
}
