const MILHAR = new Intl.NumberFormat("en-US");
const CUSTO = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const TRACO = "—";

export function formatCost(usd: number | null): string {
  if (usd == null || !Number.isFinite(usd)) return TRACO;
  return `$${CUSTO.format(usd)}`;
}

// Zero tokens vira traço; `compact` abrevia em K/M (Project detail).
export function formatTokens(total: number | null, style: "full" | "compact" = "full"): string {
  if (total == null || !Number.isFinite(total) || total === 0) return TRACO;
  if (style === "full") return MILHAR.format(total);
  if (total < 1000) return String(total);
  const mil = (total / 1000).toFixed(1);
  // 999.960 arredonda para "1000.0": sobe para M.
  if (total < 1_000_000 && Number(mil) < 1000) return `${mil}K`;
  return `${(total / 1_000_000).toFixed(1)}M`;
}

export function formatRelative(iso: string | null, now: Date): string {
  if (iso == null) return TRACO;
  const tempo = Date.parse(iso);
  if (Number.isNaN(tempo)) return TRACO;
  const segundos = Math.floor((now.getTime() - tempo) / 1000);
  if (segundos < 60) return "just now";
  const minutos = Math.floor(segundos / 60);
  if (minutos < 60) return `${minutos}m ago`;
  const horas = Math.floor(minutos / 60);
  if (horas < 24) return `${horas}h ago`;
  return `${Math.floor(horas / 24)}d ago`;
}

export function formatAttempt(n: number | null, limit: number | null): string {
  return n == null || limit == null ? TRACO : `${n}/${limit}`;
}

// Trunca para segundos: 38s, 1m 48s, 2h 06m.
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  if (total < 60) return `${total}s`;
  const dois = (n: number) => String(n).padStart(2, "0");
  if (total < 3600) return `${Math.floor(total / 60)}m ${dois(total % 60)}s`;
  return `${Math.floor(total / 3600)}h ${dois(Math.floor((total % 3600) / 60))}m`;
}

const MIN = 60_000;
const HORA = 60 * MIN;
const DIA = 24 * HORA;

// Tempo decorrido: dias com horas (a hora zerada some), depois só horas, depois só minutos.
function decorrido(ms: number): string {
  if (ms >= DIA) {
    const d = Math.floor(ms / DIA);
    const h = Math.floor((ms % DIA) / HORA);
    return h > 0 ? `${d}d ${h}h` : `${d}d`;
  }
  return restante(ms);
}

// Tempo restante: uma unidade só, arredondada para baixo.
function restante(ms: number): string {
  if (ms < MIN) return "<1m";
  if (ms >= DIA) return `${Math.floor(ms / DIA)}d`;
  if (ms >= HORA) return `${Math.floor(ms / HORA)}h`;
  return `${Math.floor(ms / MIN)}m`;
}

function parse(iso: string | null): number | null {
  if (iso == null) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : t;
}

export function waitingText(since: string | null, expiresAt: string | null, now: Date): string {
  const agora = now.getTime();
  const inicio = parse(since);
  const fim = parse(expiresAt);
  const partes: string[] = [];
  // Relógio adiantado (início no futuro) não gera tempo negativo.
  if (inicio != null) partes.push(`waiting ${decorrido(Math.max(0, agora - inicio))}`);
  if (fim != null) partes.push(fim <= agora ? "timing out now" : `times out in ${restante(fim - agora)}`);
  return partes.join(" · ");
}
