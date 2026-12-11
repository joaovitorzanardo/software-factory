import { useEffect, useState } from "react";
import { useLocation, useNavigationType, useSearchParams } from "react-router";
import { PILL_LABELS } from "../../components/StatusPill";
import { useFilterParams, type PresetPeriod } from "../../components/useFilterParams";

export const PROJECT_PRESETS: PresetPeriod[] = ["today", "week", "14d"];
const STATES = Object.keys(PILL_LABELS);

// Filtros da tela Projects. Período, status e tipo vão para a API; busca (`q`) e ordem (`sort`)
// são só do front e ficam na URL para o link ser compartilhável.
export function useProjectFilters() {
  const { filters, query, setFilter, setPeriod } = useFilterParams({
    defaultPeriod: "14d",
    presets: PROJECT_PRESETS,
    states: STATES,
  });
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigationType = useNavigationType();

  // O router atualiza a URL numa transição: o campo lê o estado local, senão perde letras na digitação rápida.
  const [search, setSearchState] = useState(params.get("q") ?? "");

  // Voltar/avançar e links (sidebar) trazem um `q` novo; as gravações da própria busca (REPLACE) não.
  useEffect(() => {
    if (navigationType !== "REPLACE") setSearchState(params.get("q") ?? "");
    // Só `location.key` dispara: `params` muda a cada letra digitada e não deve sobrescrever o campo.
  }, [location.key]);

  function setSearch(text: string) {
    setSearchState(text);
    setParams(
      (atual) => {
        const next = new URLSearchParams(atual);
        if (text) next.set("q", text);
        else next.delete("q");
        return next;
      },
      { replace: true },
    );
  }

  const ascending = params.get("sort") === "asc";

  function toggleSort() {
    const next = new URLSearchParams(params);
    if (ascending) next.delete("sort");
    else next.set("sort", "asc");
    setParams(next);
  }

  // Mantém período e ordem.
  function clear() {
    const next = new URLSearchParams(params);
    for (const key of ["q", "state", "type"]) next.delete(key);
    setSearchState("");
    setParams(next);
  }

  return { filters, query, setFilter, setPeriod, search, setSearch, ascending, toggleSort, clear };
}
