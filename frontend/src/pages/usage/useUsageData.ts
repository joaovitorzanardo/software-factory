import { apiGet, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import type { UsageIssuesResponse, UsageResponse } from "./types";

export const USAGE_POLL_MS = 30_000;
export const ISSUES_SHOWN = 5;

export type UsageData = { usage: UsageResponse; issues: UsageIssuesResponse };

// Falha marcada com a query que a causou: o usePolling guarda o último erro mesmo após trocar `deps`.
class UsageLoadError extends Error {
  constructor(
    readonly query: string,
    readonly causa: unknown,
  ) {
    super("Falha ao carregar Usage");
  }
}

// `data` é null enquanto não houver resposta da query atual; `failed` ignora UnauthorizedError.
export function useUsageData(query: URLSearchParams): {
  data: UsageData | null;
  failed: boolean;
  reload: () => void;
} {
  const { authEpoch } = useAuth();
  // A tela não pagina: `page` nunca vai à API.
  const params = new URLSearchParams(query);
  params.delete("page");
  const texto = params.toString();

  const { data, error, reload } = usePolling(
    async (signal) => {
      const issuesParams = new URLSearchParams(params);
      issuesParams.set("page_size", String(ISSUES_SHOWN));
      const sufixo = (p: string) => (p ? `?${p}` : "");
      try {
        const [usage, issues] = await Promise.all([
          apiGet<UsageResponse>(`/api/usage${sufixo(texto)}`, signal),
          apiGet<UsageIssuesResponse>(`/api/usage/issues${sufixo(issuesParams.toString())}`, signal),
        ]);
        return { query: texto, usage, issues };
      } catch (e) {
        throw new UsageLoadError(texto, e);
      }
    },
    USAGE_POLL_MS,
    [texto, authEpoch],
  );

  const atual = data?.query === texto ? { usage: data.usage, issues: data.issues } : null;
  const failed =
    error instanceof UsageLoadError && error.query === texto && !(error.causa instanceof UnauthorizedError);
  return { data: atual, failed, reload };
}
