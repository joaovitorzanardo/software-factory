import type { Provider } from "./types";

// Textos derivados do provedor. Só campos seguros: nunca conta, erro cru nem mensagem de teste.
export function accountLine(p: Provider): string | null {
  if (p.account_display) return `Signed in as ${p.account_display}${p.plan_label ? ` · ${p.plan_label}` : ""}`;
  if (p.auth_method === "api_key" && p.mask) return `API key ${p.mask}`;
  return null;
}

export function usagePercent(p: Provider): number | null {
  if (!p.window) return null;
  return Math.min(100, Math.max(0, Math.round(p.window.utilization * 100)));
}

export function usageLine(p: Provider): string {
  const percent = usagePercent(p);
  if (percent === null || !p.window) return "Usage unavailable";
  const hora = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(p.window.resets_at));
  return `5-hour usage ${percent}% · resets ${hora}`;
}

function ago(testedAt: string, now: Date): string {
  const seconds = (now.getTime() - new Date(testedAt).getTime()) / 1000;
  if (seconds < 60) return "Last tested just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `Last tested ${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `Last tested ${hours} h ago`;
  return `Last tested ${Math.floor(hours / 24)} d ago`;
}

export function testLine(p: Provider, now: Date): string {
  const first = p.last_test ? ago(p.last_test.tested_at, now) : "Not tested yet";
  let second: string | null = null;
  if (p.status === "expired") second = "Sign-in expired";
  else if (p.renewal === "auto") second = "Refreshes automatically";
  else if (p.renewal === "expires" && p.expires_at) {
    second = `Sign-in expires ${new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric" }).format(new Date(p.expires_at))}`;
  }
  return second ? `${first} · ${second}` : first;
}
