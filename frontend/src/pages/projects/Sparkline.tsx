import type { ProjectCardData } from "./types";

const LARGURA = 84;
const ALTURA = 11;
const TOPO_UTIL = 8;

// Custo diário em 84×11. Dias sem custo são pulados, mas mantêm a posição x pelo índice.
export function Sparkline({ series }: { series: ProjectCardData["cost_series"] }) {
  const conhecidos = series.flatMap((dia, i) =>
    dia.cost_usd != null && Number.isFinite(dia.cost_usd) ? [{ i, custo: dia.cost_usd }] : [],
  );
  if (conhecidos.length < 2) return null;
  const maximo = Math.max(...conhecidos.map((p) => p.custo));
  const pontos = conhecidos.map(({ i, custo }) => ({
    x: (i * LARGURA) / (series.length - 1),
    y: maximo > 0 ? TOPO_UTIL * (1 - custo / maximo) : TOPO_UTIL,
  }));
  const linha = pontos.map((p, k) => `${k === 0 ? "M" : "L"}${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(" ");
  const primeiro = pontos[0];
  const ultimo = pontos[pontos.length - 1];
  const area = `${linha} L${ultimo.x.toFixed(2)} ${ALTURA} L${primeiro.x.toFixed(2)} ${ALTURA} Z`;
  return (
    <svg style={{ display: "block", flex: "none" }} width={LARGURA} height={ALTURA} viewBox={`0 0 ${LARGURA} ${ALTURA}`} overflow="visible" aria-hidden="true">
      <path d={area} style={{ fill: "var(--color-status-success-bg)", stroke: "none" }} />
      <path
        d={linha}
        style={{ fill: "none", stroke: "var(--color-brand-accent)", strokeWidth: 1.5, strokeLinecap: "round", strokeLinejoin: "round" }}
      />
      <circle cx={ultimo.x} cy={ultimo.y} r={2} style={{ fill: "var(--color-brand-accent)" }} />
    </svg>
  );
}
