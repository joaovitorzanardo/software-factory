import { apiGet } from "../api/client";
import type { HeaderResponse, HealthResponse } from "../api/types";
import { usePolling } from "../api/usePolling";
import { useAuth } from "../auth/AuthContext";

export const SHELL_POLL_MS = 30_000;

// Dados da casca (sidebar e header). Com erro (inclusive 401) o valor vira null.
export function useShellData(): { header: HeaderResponse | null; health: HealthResponse | null } {
  const { authEpoch } = useAuth();
  const header = usePolling((s) => apiGet<HeaderResponse>("/api/header", s), SHELL_POLL_MS, [authEpoch]);
  const health = usePolling((s) => apiGet<HealthResponse>("/api/health", s), SHELL_POLL_MS, [authEpoch]);
  return {
    header: header.error ? null : header.data,
    health: health.error ? null : health.data,
  };
}
