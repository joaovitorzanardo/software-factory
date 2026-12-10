import { useMemo } from "react";
import { useSearchParams } from "react-router";

export type PresetPeriod = "today" | "week" | "14d" | "30d";
// Datas em `YYYY-MM-DD`, sempre no fuso local.
export type PeriodValue = { period: PresetPeriod } | { period: "range"; from: string; to: string };

type FilterKey = "state" | "type" | "project" | "epic";

export type Filters = Record<FilterKey, string | null> & { period: PeriodValue; page: number };

type Options = {
  defaultPeriod: PresetPeriod;
  presets: PresetPeriod[];
  states?: readonly string[];
};

const FILTER_KEYS: FilterKey[] = ["state", "type", "project", "epic"];

// `YYYY-MM-DD` → Date local. Não usar `new Date(texto)`: ele lê a data como UTC.
export function parseDay(texto: string): Date {
  const [ano, mes, dia] = texto.split("-").map(Number);
  return new Date(ano, mes - 1, dia);
}

export function formatDay(data: Date): string {
  const doisDigitos = (n: number) => String(n).padStart(2, "0");
  return `${data.getFullYear()}-${doisDigitos(data.getMonth() + 1)}-${doisDigitos(data.getDate())}`;
}

// Ida e volta: o Date aceita 2026-02-30 e vira março, então só vale se formatar igual.
function diaValido(texto: string | null): texto is string {
  return texto !== null && /^\d{4}-\d{2}-\d{2}$/.test(texto) && formatDay(parseDay(texto)) === texto;
}

function lerPeriodo(params: URLSearchParams, { defaultPeriod, presets }: Options): PeriodValue {
  const period = params.get("period");
  if (period === "range") {
    const from = params.get("from");
    const to = params.get("to");
    if (diaValido(from) && diaValido(to) && from <= to) return { period, from, to };
  }
  return { period: presets.find((p) => p === period) ?? defaultPeriod };
}

function lerPagina(params: URLSearchParams): number {
  const page = params.get("page") ?? "";
  return /^[1-9]\d*$/.test(page) && Number.isSafeInteger(Number(page)) ? Number(page) : 1;
}

function lerFiltros(params: URLSearchParams, options: Options): Filters {
  const state = params.get("state") || null;
  return {
    state: state !== null && options.states && !options.states.includes(state) ? null : state,
    type: params.get("type") || null,
    project: params.get("project") || null,
    epic: params.get("epic") || null,
    period: lerPeriodo(params, options),
    page: lerPagina(params),
  };
}

// Só o que é válido, no formato da API. A página 1 é o padrão e fica de fora.
function montarQuery({ period, page, ...valores }: Filters): string {
  const query = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const valor = valores[key];
    if (valor) query.set(key, valor);
  }
  for (const [key, valor] of Object.entries(period)) query.set(key, valor);
  if (page > 1) query.set("page", String(page));
  return query.toString();
}

// Filtros das listas guardados na URL: cada mudança entra no histórico, e valor inválido
// na URL vira o padrão em vez de chegar à API.
export function useFilterParams(options: Options) {
  const [params, setParams] = useSearchParams();
  const filters = lerFiltros(params, options);
  const texto = montarQuery(filters);
  // Mesma query, mesmo objeto: as telas usam `query` como dependência de efeito.
  const query = useMemo(() => new URLSearchParams(texto), [texto]);

  function gravar(mudar: (next: URLSearchParams) => void) {
    const next = new URLSearchParams(params);
    mudar(next);
    setParams(next);
  }

  function setFilter(key: FilterKey, value: string | null) {
    gravar((next) => {
      if (value) next.set(key, value);
      else next.delete(key);
      next.delete("page");
    });
  }

  function setPeriod(value: PeriodValue) {
    gravar((next) => {
      for (const key of ["period", "from", "to", "page"]) next.delete(key);
      for (const [key, valor] of Object.entries(value)) next.set(key, valor);
    });
  }

  function setPage(page: number) {
    gravar((next) => {
      if (page > 1) next.set("page", String(page));
      else next.delete("page");
    });
  }

  return { filters, setFilter, setPeriod, setPage, query };
}
