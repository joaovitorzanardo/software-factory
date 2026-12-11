import { useState } from "react";
import { formatCost } from "../../components/format";
import { formatShare, stageName, validCost } from "./usageFormat";
import type { StageCosts } from "./types";
import styles from "./StackedBar.module.css";

export type BarTone = "plan" | "implement" | "review" | "input" | "cache_write" | "cache_read" | "output" | "other";
export type BarSegment = { key: string; label: string; tone: BarTone; value: number; text: string; inner?: string };

export function stageTone(stage: string): BarTone {
  return stage === "plan" || stage === "implement" || stage === "review" ? stage : "other";
}

const ETAPAS = ["plan", "implement", "review"] as const;

// Segmentos por etapa; o % é da soma das etapas desenhadas.
export function stageSegments(stages: StageCosts): BarSegment[] {
  const partes = ETAPAS.map((e) => ({ e, v: stages[e]?.cost_usd ?? null })).filter((p) => validCost(p.v));
  const soma = partes.reduce((s, p) => s + (p.v as number), 0);
  return partes.map(({ e, v }) => ({
    key: e,
    label: stageName(e),
    tone: stageTone(e),
    value: v as number,
    text: `${stageName(e)} · ${formatCost(v)} · ${formatShare((v as number) / soma)}`,
  }));
}

type StackedBarProps = {
  label: string;
  segments: BarSegment[];
  size: "issue" | "kind" | "project" | "mix";
  // Largura da barra sobre o espaço disponível (0 a 1).
  scale?: number;
};

// Barra empilhada em CSS puro. Segmento sem valor positivo não entra.
export function StackedBar({ label, segments, size, scale = 1 }: StackedBarProps) {
  const [ativo, setAtivo] = useState<string | null>(null);
  const visiveis = segments.filter((s) => Number.isFinite(s.value) && s.value > 0);
  const largura = Number.isFinite(scale) ? Math.min(1, Math.max(0, scale)) : 0;
  const nome = visiveis.length ? `${label}: ${visiveis.map((s) => s.text).join(", ")}` : label;
  return (
    <div
      className={styles.bar}
      data-size={size}
      role="img"
      aria-label={nome}
      style={{ width: `${largura * 100}%` }}
    >
      {visiveis.map((s) => (
        <div
          key={s.key}
          className={styles.segment}
          data-tone={s.tone}
          style={{ flexGrow: s.value }}
          onPointerEnter={() => setAtivo(s.key)}
          onPointerLeave={() => setAtivo((atual) => (atual === s.key ? null : atual))}
        >
          {s.inner}
          {ativo === s.key && (
            <span className={styles.tooltip} role="tooltip">
              {s.text}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}
