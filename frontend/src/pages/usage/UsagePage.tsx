import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router";
import { useAuth } from "../../auth/AuthContext";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { FilterBar } from "../../components/FilterBar";
import { PeriodPicker } from "../../components/PeriodPicker";
import { Select } from "../../components/Select";
import { useFilterParams, type PresetPeriod } from "../../components/useFilterParams";
import { PAGES } from "../../shell/pages";
import { IssueCostTable } from "./IssueCostTable";
import { PipelinePanel } from "./PipelinePanel";
import { ProjectCostPanel } from "./ProjectCostPanel";
import { TokenMixPanel } from "./TokenMixPanel";
import { UsageCards } from "./UsageCards";
import type { UsageResponse } from "./types";
import { periodText } from "./usageFormat";
import { useUsageData } from "./useUsageData";
import styles from "./UsagePage.module.css";

const PRESETS: PresetPeriod[] = ["today", "week", "14d"];
const SEM_OPCOES: UsageResponse["options"] = { projects: [], types: [], epics: [] };

// Tela Usage (Figma 237:5303): filtros na URL, cards, painéis de custo e tabela de issues.
export function UsagePage() {
  const { filters, setFilter, setPeriod, query } = useFilterParams({ defaultPeriod: "14d", presets: PRESETS });
  const [params, setParams] = useSearchParams();
  const { data, failed, reload } = useUsageData(query);
  const { unauthorized } = useAuth();

  // Guarda as últimas opções para os selects não perderem os rótulos enquanto a nova query carrega.
  const ultimas = useRef(SEM_OPCOES);
  const options = data?.usage.options ?? ultimas.current;
  useEffect(() => {
    if (data) ultimas.current = data.usage.options;
  }, [data]);

  const periodo = periodText(filters.period);
  const comFiltro = Boolean(filters.project || filters.type || filters.epic);

  // Uma única navegação: vários setFilter no mesmo clique gravariam sobre os mesmos params.
  function limpar() {
    const next = new URLSearchParams();
    for (const key of ["period", "from", "to"]) {
      const valor = params.get(key);
      if (valor) next.set(key, valor);
    }
    setParams(next);
  }

  return (
    <>
      <div className={styles.head}>
        <h1 className={styles.title}>{PAGES.usage.label}</h1>
        <p className={styles.lede}>
          Where the factory’s estimated cost goes: by project, pipeline stage and session. Tests are not counted.
        </p>
      </div>
      <FilterBar period={<PeriodPicker value={filters.period} onChange={setPeriod} presets={PRESETS} />}>
        <Select
          label="Project"
          allLabel="All projects"
          options={options.projects.map((p) => ({ value: p.id, label: p.name ?? p.id }))}
          value={filters.project}
          onChange={(v) => setFilter("project", v)}
        />
        <Select
          label="Type"
          allLabel="All types"
          options={options.types.map((t) => ({ value: t, label: t }))}
          value={filters.type}
          onChange={(v) => setFilter("type", v)}
        />
        <Select
          label="Epic"
          allLabel="All epics"
          options={options.epics.map((e) => ({ value: e.identifier, label: e.title ? `${e.identifier} · ${e.title}` : e.identifier }))}
          value={filters.epic}
          onChange={(v) => setFilter("epic", v)}
        />
      </FilterBar>
      {failed && (
        <Alert
          tone="danger"
          title="Couldn't load usage data."
          action={
            <Button size="small" onClick={reload}>
              Retry
            </Button>
          }
        />
      )}
      {!data && !failed && !unauthorized && (
        <p role="status" className={styles.loading}>
          Loading usage…
        </p>
      )}
      {data && (
        <>
          <UsageCards cards={data.usage.cards} />
          {data.usage.token_mix.length === 0 ? (
            <EmptyState
              title={comFiltro ? "No sessions match these filters" : "No sessions in this period"}
              description={comFiltro ? "Try other filters or a longer period." : "Costs show up here once the factory runs a session."}
              action={
                comFiltro ? (
                  <Button onClick={limpar}>Clear filters</Button>
                ) : undefined
              }
            />
          ) : (
            <>
              {data.usage.summary && <p className={styles.summary}>{data.usage.summary}</p>}
              <ProjectCostPanel rows={data.usage.by_project} periodLabel={periodo} onSelect={(id) => setFilter("project", id)} />
              <div className={styles.pair}>
                <PipelinePanel groups={data.usage.by_kind} note={data.usage.notes.by_kind} />
                <TokenMixPanel rows={data.usage.token_mix} note={data.usage.notes.token_mix} />
              </div>
              <IssueCostTable data={data.issues} periodLabel={periodo} />
              <p className={styles.footer}>
                cost is the estimate at API prices recorded per session; with a Claude subscription it is not the amount billed.
                Outlier = more than 2× the median issue. run_tests is not counted.
              </p>
            </>
          )}
        </>
      )}
    </>
  );
}
