import type { IssueExpandedData } from "../../api/types";

// "View diff": a aba de arquivos do PR; sem PR, o compare da branch; sem nenhum, null (o botão some).
export function diffUrl(item: Pick<IssueExpandedData, "links">): string | null {
  const { pr, compare } = item.links;
  return pr ? `${pr}/files` : (compare ?? null);
}

// "View PR": o link do PR, ou a url do objeto pr quando links.pr não veio.
export function prUrl(item: Pick<IssueExpandedData, "links" | "pr">): string | null {
  return item.links.pr ?? item.pr?.url ?? null;
}
