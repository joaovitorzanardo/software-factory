import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { apiGet, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { Alert } from "../../components/Alert";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { FilterBar } from "../../components/FilterBar";
import { PeriodPicker } from "../../components/PeriodPicker";
import { Pagination } from "../../components/Pagination";
import { Select } from "../../components/Select";
import { PILL_LABELS } from "../../components/StatusPill";
import { executionPath, PAGES } from "../../shell/pages";
import { SHELL_POLL_MS } from "../../shell/useShellData";
import { ExecutionsTable } from "./ExecutionsTable";
import styles from "./ExecutionsPage.module.css";
import type { ExecutionsResponse } from "./types";
import { EXECUTION_PRESETS, PAGE_SIZE, useExecutionFilters } from "./useExecutionFilters";

const IDLE_POLL_MS = 300_000;
const STATUS_OPTIONS = Object.entries(PILL_LABELS).map(([value, label]) => ({ value, label }));
const ATIVOS = new Set(["running", "waiting", "queued"]);

// Erro de carga marcado com a query que o causou: o usePolling guarda o último erro até
// uma carga dar certo, e ele não vale para o filtro seguinte.
class LoadError {
  constructor(
    readonly key: string,
    readonly cause: unknown,
  ) {}
}

function Placeholders() {
  return (
    <div role="status" aria-label="Loading executions" className={styles.placeholders}>
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className={styles.placeholder} />
      ))}
    </div>
  );
}

export function ExecutionsPage() {
  const { filters, setFilter, setPeriod, setPage, sort, toggleSort, apiQuery } = useExecutionFilters();
  const { authEpoch } = useAuth();
  const navigate = useNavigate();
  const [openId, setOpenId] = useState<string | null>(null);
  const key = apiQuery;

  // Sem dados ainda, assume issue rodando (30 s); só a página sem nenhuma ativa relaxa para 5 min.
  // /api/executions consulta o Temporal e o usePolling aborta a chamada anterior: não vai abaixo de 30 s.
  const [ativa, setAtiva] = useState(true);

  const { data, error, reload } = usePolling(
    async (signal) => {
      try {
        const body = await apiGet<ExecutionsResponse>(`/api/executions?${key}`, signal);
        return { key, body };
      } catch (e) {
        throw new LoadError(key, e);
      }
    },
    ativa ? SHELL_POLL_MS : IDLE_POLL_MS,
    [key, authEpoch],
  );

  useEffect(() => {
    if (data) setAtiva(data.body.items.some((i) => i.state != null && ATIVOS.has(i.state)));
  }, [data]);

  const falha = error instanceof LoadError && error.key === key ? error.cause : null;
  const falhou = falha !== null && !(falha instanceof UnauthorizedError);
  const sessaoExpirada = falha instanceof UnauthorizedError;
  const dadosAtuais = data?.key === key;
  const body = dadosAtuais ? data.body : null;
  const types = data?.body.options.types ?? [];

  // Página além do fim (URL antiga ou total que encolheu no polling): volta para a última válida.
  useEffect(() => {
    if (body && body.total > 0 && body.items.length === 0 && filters.page > 1) {
      setPage(Math.ceil(body.total / PAGE_SIZE));
    }
    // `setPage` muda a cada render; o efeito depende só dos dados e da página.
  }, [body, filters.page]);

  const carregando = !sessaoExpirada && !falhou && !dadosAtuais;
  const semDados = falha !== null && !dadosAtuais;
  const vazio = body !== null && body.total === 0;
  const agora = new Date();

  const retry = (
    <Button size="small" onClick={reload}>
      Retry
    </Button>
  );

  const total = body?.total;
  const subtitulo = "every issue the factory picked up, through Planning, Implementation and Review.";

  return (
    <>
      <header className={styles.cabecalho}>
        <h1 className={styles.titulo}>{PAGES.executions.label}</h1>
        <p className={styles.subtitulo}>
          {total !== undefined ? `${total} ${total === 1 ? "issue" : "issues"} · ${subtitulo}` : `Every issue the factory picked up, through Planning, Implementation and Review.`}
        </p>
      </header>

      <FilterBar period={<PeriodPicker value={filters.period} onChange={setPeriod} presets={EXECUTION_PRESETS} />}>
        <Select label="Status" allLabel="All statuses" options={STATUS_OPTIONS} value={filters.state} onChange={(v) => setFilter("state", v)} />
        <Select
          label="Type"
          allLabel="All types"
          options={types.map((t) => ({ value: t, label: t }))}
          value={filters.type}
          onChange={(v) => setFilter("type", v)}
        />
      </FilterBar>

      {body && !body.temporal_available && (
        <Alert tone="attention" title="Can't reach Temporal" description="Live states are unavailable." />
      )}
      {body?.truncated && (
        <Alert
          tone="info"
          title="Some runs aren't counted"
          description="There are too many runs in this period. Choose a shorter one."
        />
      )}
      {falhou &&
        (semDados ? (
          <Alert tone="danger" title="Couldn't load executions" description="Check that the factory API is running." action={retry} />
        ) : (
          <Alert tone="attention" title="Couldn't refresh executions" description="Showing the last loaded data." action={retry} />
        ))}

      {carregando && <Placeholders />}
      {vazio && (
        <div className={styles.vazio}>
          <EmptyState title="No issues in this period" description="Issues the factory picks up from Linear show up here." />
        </div>
      )}
      {body && !vazio && (
        <section className={styles.painel} aria-label="Execution history">
          <div className={styles.toolbar}>
            <h2 className={styles.titulo2}>All issues</h2>
            <span className={styles.contagem}>{`${body.total} ${body.total === 1 ? "issue" : "issues"}`}</span>
            <button type="button" className={styles.ordenar} onClick={toggleSort}>
              {sort === "cost" ? "Highest cost first ↓" : "Updated first ↓"}
            </button>
          </div>
          {body.items.length > 0 && (
            <ExecutionsTable
              rows={body.items}
              now={agora}
              openId={openId}
              onToggle={(id) => setOpenId((atual) => (atual === id ? null : id))}
              onOpenExecution={(id) => navigate(executionPath(id))}
              onAnswer={(id) => navigate(executionPath(id))}
            />
          )}
          <Pagination page={filters.page} pageSize={PAGE_SIZE} total={body.total} noun="issues" onPageChange={setPage} />
        </section>
      )}
    </>
  );
}
