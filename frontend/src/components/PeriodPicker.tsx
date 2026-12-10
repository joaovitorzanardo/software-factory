import { useRef, useState, type RefObject } from "react";
import { DayPicker, type DateRange } from "react-day-picker";
import "react-day-picker/style.css";
import { Button } from "./Button";
import styles from "./PeriodPicker.module.css";
import { useDismiss } from "./useDismiss";
import { formatDay, parseDay, type PeriodValue, type PresetPeriod } from "./useFilterParams";

export const PERIOD_LABELS: Record<PresetPeriod, string> = {
  today: "Today",
  week: "This week",
  "14d": "Last 14 days",
  "30d": "Last 30 days",
};

const DIA_CURTO = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });

function rotuloCustom(value: PeriodValue): string {
  if (value.period !== "range") return "Custom";
  return `${DIA_CURTO.format(parseDay(value.from))} – ${DIA_CURTO.format(parseDay(value.to))}`;
}

type PeriodPickerProps = {
  value: PeriodValue;
  onChange: (value: PeriodValue) => void;
  presets: PresetPeriod[];
};

// Período das listas (Figma 197:4851): presets num clique e "Custom" com calendário.
export function PeriodPicker({ value, onChange, presets }: PeriodPickerProps) {
  const custom = useRef<HTMLButtonElement>(null);
  const popover = useRef<HTMLDivElement>(null);
  const [aberto, setAberto] = useState(false);

  function fechar() {
    setAberto(false);
    custom.current?.focus({ preventScroll: true });
  }

  // No clique fora, o navegador move o foco para o alvo: só Esc devolve o foco ao Custom.
  useDismiss(aberto, [custom, popover], (motivo) => (motivo === "escape" ? fechar() : setAberto(false)));

  return (
    <div className={styles.picker}>
      {presets.map((p) => (
        <button
          key={p}
          type="button"
          className={styles.preset}
          aria-pressed={value.period === p}
          onClick={() => onChange({ period: p })}
        >
          {PERIOD_LABELS[p]}
        </button>
      ))}
      <span className={styles.divider} aria-hidden="true" />
      <button
        ref={custom}
        type="button"
        className={styles.custom}
        aria-pressed={value.period === "range"}
        aria-haspopup="dialog"
        aria-expanded={aberto}
        onClick={() => (aberto ? fechar() : setAberto(true))}
      >
        <span className={styles.calendarIcon} aria-hidden="true" />
        {rotuloCustom(value)}
        <span className={styles.chevron} aria-hidden="true" />
      </button>
      {aberto && (
        <CustomRange
          ref={popover}
          value={value}
          onCancel={fechar}
          onApply={(range) => {
            onChange(range);
            fechar();
          }}
        />
      )}
    </div>
  );
}

type CustomRangeProps = {
  ref: RefObject<HTMLDivElement | null>;
  value: PeriodValue;
  onCancel: () => void;
  onApply: (value: PeriodValue) => void;
};

// Montado só enquanto aberto: o rascunho recomeça do período atual a cada abertura.
function CustomRange({ ref, value, onCancel, onApply }: CustomRangeProps) {
  const [rascunho, setRascunho] = useState<DateRange | undefined>(
    value.period === "range" ? { from: parseDay(value.from), to: parseDay(value.to) } : undefined,
  );
  const { from, to } = rascunho ?? {};

  return (
    // tabIndex mantém o foco aqui dentro quando o clique cai no fundo do popover.
    <div ref={ref} role="dialog" aria-label="Custom range" tabIndex={-1} className={styles.popover}>
      <div className={styles.calendar}>
        <DayPicker
          mode="range"
          required
          resetOnSelect
          autoFocus
          selected={rascunho}
          onSelect={setRascunho}
          defaultMonth={from}
          disabled={{ after: new Date() }}
        />
      </div>
      <div className={styles.actions}>
        <Button variant="ghost" size="small" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          variant="primary"
          size="small"
          disabled={!from || !to}
          onClick={() => {
            if (from && to) onApply({ period: "range", from: formatDay(from), to: formatDay(to) });
          }}
        >
          Apply
        </Button>
      </div>
    </div>
  );
}
