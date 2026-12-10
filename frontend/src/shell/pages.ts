// Telas da casca: rota e rótulo da sidebar.
export type PageKey = "overview" | "executions" | "projects" | "usage" | "settings";

export const PAGES: Record<PageKey, { path: string; label: string }> = {
  overview: { path: "/", label: "Overview" },
  executions: { path: "/executions", label: "Executions" },
  projects: { path: "/projects", label: "Projects" },
  usage: { path: "/usage", label: "Usage" },
  settings: { path: "/settings", label: "Settings" },
};

export function executionPath(ref: string): string {
  return `/executions/${encodeURIComponent(ref)}`;
}
