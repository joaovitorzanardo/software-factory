import type { Provider } from "./types";

// Resposta do POST /api/providers/codex/signin.
export type DeviceCodeStart = {
  signin_id: string;
  method: "device_code";
  url: string;
  user_code: string;
  interval: number;
  expires_at: string;
};

// `message` e `error` existem na API, mas a tela não os mostra.
export type SignInStatus = {
  state: "pending" | "connected" | "expired" | "denied" | "failed";
  message: string | null;
  error: string | null;
  provider?: Provider;
};

// "m:ss" até `expiresAt`; arredonda para cima e nunca fica negativo.
export function formatRemaining(expiresAt: string, now: Date): string {
  const segundos = Math.max(0, Math.ceil((Date.parse(expiresAt) - now.getTime()) / 1000));
  return `${Math.floor(segundos / 60)}:${String(segundos % 60).padStart(2, "0")}`;
}

// Resposta do POST /api/providers/claude/signin.
export type OAuthStart = { signin_id: string; method: "oauth_code"; url: string; expires_at: string };

// Resposta do POST …/signin/{id}/code. `message` e `error` nunca vão para a tela.
export type CodeResult = {
  state: "pending" | "connected" | "expired" | "failed";
  message: string | null;
  error: string | null;
  provider?: Provider;
};
