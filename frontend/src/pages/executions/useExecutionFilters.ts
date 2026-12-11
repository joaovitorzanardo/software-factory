import { useSearchParams } from "react-router";
import { PILL_LABELS } from "../../components/StatusPill";
import { useFilterParams, type PresetPeriod } from "../../components/useFilterParams";
import type { ExecutionSort } from "./types";

export const EXECUTION_PRESETS: PresetPeriod[] = ["today", "week", "14d"];
export const PAGE_SIZE = 25;
const STATES = Object.keys(PILL_LABELS);

// Filtros da tela Executions: período, status, tipo e página vêm do useFilterParams;
// a ordenação (`?sort=cost`, `updated` é o padrão e fica fora da URL) é daqui.
export function useExecutionFilters() {
  const { filters, query, setFilter, setPeriod, setPage } = useFilterParams({
    defaultPeriod: "14d",
    presets: EXECUTION_PRESETS,
    states: STATES,
  });
  const [params, setParams] = useSearchParams();
  const sort: ExecutionSort = params.get("sort") === "cost" ? "cost" : "updated";

  // Trocar a ordem volta para a página 1.
  function toggleSort() {
    const next = new URLSearchParams(params);
    if (sort === "cost") next.delete("sort");
    else next.set("sort", "cost");
    next.delete("page");
    setParams(next);
  }

  // Correção de página fora do intervalo: troca a entrada do histórico em vez de empilhar outra,
  // senão o Back volta para a página inválida e a correção a empilha de novo.
  function clampPage(n: number) {
    const next = new URLSearchParams(params);
    if (n <= 1) next.delete("page");
    else next.set("page", String(n));
    setParams(next, { replace: true });
  }

  const api = new URLSearchParams(query);
  if (sort === "cost") api.set("sort", "cost");
  api.set("page_size", String(PAGE_SIZE));

  return { filters, setFilter, setPeriod, setPage, clampPage, sort, toggleSort, apiQuery: api.toString() };
}
