import type { Provider } from "./types";

// Textos derivados do provedor. Só campos seguros: nunca conta, erro cru nem mensagem de teste.
export function accountLine(p: Provider): string | null {
  if (p.account_display) return `Signed in as ${p.account_display}${p.plan_label ? ` · ${p.plan_label}` : ""}`;
  if (p.auth_method === "api_key" && p.mask) return `API key ${p.mask}`;
  return null;
}

export function usagePercent(p: Provider): number | null {
  if (p.status === "expired" || !p.window) return null;
  return Math.min(100, Math.max(0, Math.round(p.window.utilization * 100)));
}

function hora(data: Date): string {
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false }).format(data);
}

export function usageLine(p: Provider): string {
  const percent = usagePercent(p);
  if (percent === null || !p.window) return "Usage unavailable";
  return `5-hour usage ${percent}% · resets ${hora(new Date(p.window.resets_at))}`;
}

// Tempo relativo curto; relógio do servidor adiantado cai em "just now".
function relative(testedAt: string, now: Date): string {
  const seconds = (now.getTime() - new Date(testedAt).getTime()) / 1000;
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

export function testLine(p: Provider, now: Date): string {
  const first = p.last_test ? `Last tested ${relative(p.last_test.tested_at, now)}` : "Not tested yet";
  let second: string | null = null;
  if (p.status === "expired") second = "Sign-in expired";
  else if (p.renewal === "auto") second = "Refreshes automatically";
  else if (p.renewal === "expires" && p.expires_at) {
    second = `Sign-in expires ${new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric" }).format(new Date(p.expires_at))}`;
  }
  return second ? `${first} · ${second}` : first;
}

// Quando as tarefas pausadas voltam: só a hora se for hoje; senão, com o dia.
export function resumesLine(resumesAt: string | null, now: Date): string | null {
  if (!resumesAt) return null;
  const data = new Date(resumesAt);
  const dia = data.toDateString() === now.toDateString() ? "" : `${new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(data)}, `;
  return `Resumes ${dia}${hora(data)}.`;
}

export function methodLabel(m: Provider["auth_method"]): string {
  if (m === "account") return "Account (subscription)";
  if (m === "api_key") return "API key";
  return "Not set";
}

// "Tested today at 14:28 · 2 min ago" ou "Tested Nov 28 at 14:28 · 3 d ago".
export function testedLine(testedAt: string, now: Date): string {
  const data = new Date(testedAt);
  const dia = data.toDateString() === now.toDateString()
    ? "today"
    : new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(data);
  return `Tested ${dia} at ${hora(data)} · ${relative(testedAt, now)}`;
}

export type ConnectionNotice = {
  tone: "attention" | "danger";
  title: string;
  description: string | null;
  signIn: boolean;
  replaceKey: boolean;
  retry: boolean;
};

// Nome da conta que o usuário reconhece em "Your … sign-in".
const SIGN_IN_NAME: Record<Provider["id"], string> = { claude: "Claude", codex: "ChatGPT" };

function dataLonga(iso: string): string {
  const data = new Date(iso);
  return `${new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" }).format(data)} at ${hora(data)}`;
}

// Aviso persistente de conexão do card. Só usa campos estruturados: nunca a mensagem livre do teste.
export function connectionAlert(p: Provider, now: Date): ConnectionNotice | null {
  const test = p.last_test;
  const status = test ? (test.http_status !== null ? ` (${test.http_status})` : "") : "";
  const tested = test ? testedLine(test.tested_at, now) : null;
  // Credencial do ambiente: não há login nem troca de chave por aqui; só editar o .env.
  const env = p.managed_by_env;
  const atualizar = p.env_var ? `Update ${p.env_var} in .env` : "Update the environment variable in .env";
  if (p.status === "expired" && p.status_reason === "credential_expired") {
    const quando = p.expired_at ? ` on ${dataLonga(p.expired_at)}` : "";
    return {
      tone: "attention", title: "Sign-in expired",
      description: `Your ${SIGN_IN_NAME[p.id]} sign-in expired${quando}. ${env ? `${atualizar}.` : "Sign in again."}`,
      signIn: !env && p.auth_method === "account", replaceKey: false, retry: false,
    };
  }
  if (p.status === "expired" && p.status_reason === "test_rejected") {
    const key = p.auth_method === "api_key";
    return {
      tone: "danger",
      title: `${p.label} rejected the credential${status}. ${env ? `${atualizar} to reconnect.` : `${key ? "Replace the key" : "Sign in again"} to reconnect.`}`,
      description: tested, signIn: !env && p.auth_method === "account", replaceKey: !env && key, retry: true,
    };
  }
  if (p.status === "test_failed") {
    const http = test?.http_status ?? null;
    let title = "Connection test failed.";
    if (test?.error_code === "network") title = `Couldn't reach ${p.label}. Check the network and retry.`;
    else if (test?.error_code === "blocked") title = `The request to ${p.label} was blocked before reaching the provider${http !== null ? ` (${http})` : ""}.`;
    else if (test?.error_code === "provider_error") title = `${p.label} returned an error${http !== null ? ` (${http})` : ""}.`;
    return { tone: "danger", title, description: tested, signIn: false, replaceKey: false, retry: true };
  }
  return null;
}
