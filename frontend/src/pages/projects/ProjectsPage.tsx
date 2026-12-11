import { apiGet, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { Alert } from "../../components/Alert";
import { Button, ExternalLinkButton } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { FilterBar } from "../../components/FilterBar";
import { formatRelative } from "../../components/format";
import { PeriodPicker } from "../../components/PeriodPicker";
import { Select } from "../../components/Select";
import { PILL_LABELS } from "../../components/StatusPill";
import { PAGES } from "../../shell/pages";
import { periodLabel } from "./format";
import { ProjectCard } from "./ProjectCard";
import styles from "./ProjectsPage.module.css";
import type { ProjectsResponse } from "./types";
import { PROJECT_PRESETS, useProjectFilters } from "./useProjectFilters";

const POLLING_MS = 30_000;
const SETUP_GUIDE = "https://github.com/joaovitorzanardo/software-factory#setup";
const STATUS_OPTIONS = Object.entries(PILL_LABELS).map(([value, label]) => ({ value, label }));

// Erro de carga marcado com o filtro que o causou: o usePolling guarda o último erro até
// uma carga dar certo, e ele não vale para o filtro seguinte.
class LoadError {
  constructor(
    readonly key: string,
    readonly cause: unknown,
  ) {}
}

function Placeholders() {
  return (
    <div role="status" aria-label="Loading projects" className={styles.lista}>
      {[0, 1, 2].map((i) => (
        <div key={i} className={styles.placeholder} />
      ))}
    </div>
  );
}

export function ProjectsPage() {
  const { filters, query, setFilter, setPeriod, search, setSearch, ascending, toggleSort, clear } = useProjectFilters();
  const { authEpoch } = useAuth();
  const key = query.toString();

  // `key` vai junto dos dados para saber de qual filtro eles são.
  const { data, error, reload } = usePolling(
    async (signal) => {
      try {
        const body = await apiGet<ProjectsResponse>(`/api/projects?${key}`, signal);
        return { key, body, at: new Date() };
      } catch (e) {
        throw new LoadError(key, e);
      }
    },
    POLLING_MS,
    [key, authEpoch],
  );

  const falha = error instanceof LoadError && error.key === key ? error.cause : null;
  const falhou = falha !== null && !(falha instanceof UnauthorizedError);
  const sessaoExpirada = falha instanceof UnauthorizedError;
  const dadosAtuais = data?.key === key;
  const types = data?.body.options.types ?? [];

  const busca = search.trim().toLowerCase();
  const itens = (data?.body.items ?? []).filter(
    (p) => !busca || p.name.toLowerCase().includes(busca) || (p.prefix ?? "").toLowerCase().includes(busca),
  );
  const visiveis = ascending ? itens.slice().reverse() : itens;

  const semProjetos = dadosAtuais && data.body.items.length === 0 && !filters.state;
  const semResultado = dadosAtuais && !semProjetos && visiveis.length === 0;
  // Dados do filtro anterior sem nada a mostrar: não vale o vazio do filtro novo.
  const carregando = !sessaoExpirada && !falhou && (data === null || (!dadosAtuais && visiveis.length === 0));
  // Falha do filtro atual sem dados dele: nada de cards do filtro anterior.
  const semDados = falha !== null && !dadosAtuais;
  const agora = new Date();

  const retry = (
    <Button size="small" onClick={reload}>
      Retry
    </Button>
  );

  return (
    <>
      <header className={styles.cabecalho}>
        <h1 className={styles.titulo}>{PAGES.projects.label}</h1>
        <p className={styles.subtitulo}>Token usage and execution health, grouped by project.</p>
        {data && !semDados && <span className={styles.atualizado}>Updated {formatRelative(data.at.toISOString(), agora)}</span>}
      </header>

      {data && !semDados && !data.body.temporal_available && (
        <Alert
          tone="attention"
          title="Can't reach Temporal"
          description="Failed, running and queued counts are unavailable."
        />
      )}
      {data && !semDados && data.body.truncated && (
        <Alert
          tone="info"
          title="Some runs aren't counted"
          description="There are too many runs in this period. Choose a shorter one."
        />
      )}

      <FilterBar period={<PeriodPicker value={filters.period} onChange={setPeriod} presets={PROJECT_PRESETS} />}>
        <input
          type="search"
          className={styles.busca}
          aria-label="Search projects"
          placeholder="Search projects…"
          value={search}
          onChange={(ev) => setSearch(ev.target.value)}
        />
        <Select label="Status" allLabel="All statuses" options={STATUS_OPTIONS} value={filters.state} onChange={(v) => setFilter("state", v)} />
        <Select
          label="Type"
          allLabel="All types"
          options={types.map((t) => ({ value: t, label: t }))}
          value={filters.type}
          onChange={(v) => setFilter("type", v)}
        />
      </FilterBar>

      {falhou &&
        (semDados ? (
          <Alert tone="danger" title="Couldn't load projects" description="Check that the factory API is running." action={retry} />
        ) : (
          <Alert tone="attention" title="Couldn't refresh projects" description="Showing the last loaded data." action={retry} />
        ))}

      {data && !semProjetos && !semDados && !carregando && (
        <div className={styles.linhaLista}>
          <h2 className={styles.contagem}>{`${visiveis.length} ${visiveis.length === 1 ? "project" : "projects"}`}</h2>
          <span className={styles.resumo}>Usage and runs · {periodLabel(filters.period)}</span>
          <button type="button" className={styles.ordenar} onClick={toggleSort}>
            {ascending ? "Sort by: Token usage ↑" : "Sort by: Token usage ↓"}
          </button>
        </div>
      )}

      {carregando && <Placeholders />}
      {semProjetos && (
        <div className={styles.vazio}>
          <EmptyState
            title="Connect your first project"
            description="Link a GitHub repo in a Linear project's Resources and add a .factory.toml with test_command."
            action={<ExternalLinkButton href={SETUP_GUIDE}>Read setup guide</ExternalLinkButton>}
          />
        </div>
      )}
      {semResultado && (
        <div className={styles.vazio}>
          <EmptyState
            title="No projects match"
            description="Try a different search or clear the filters."
            action={<Button onClick={clear}>Clear filters</Button>}
          />
        </div>
      )}
      {!carregando && !semProjetos && !semResultado && !semDados && visiveis.length > 0 && (
        <div className={styles.lista} aria-busy={!dadosAtuais || undefined}>
          {visiveis.map((p) => (
            <ProjectCard key={p.id} project={p} period={filters.period} now={agora} />
          ))}
        </div>
      )}

      <footer className={styles.rodape}>
        <a href="https://linear.app" target="_blank" rel="noopener noreferrer">
          Issue tracking powered by Linear ↗
        </a>
      </footer>
    </>
  );
}
