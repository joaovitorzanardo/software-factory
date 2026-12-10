import { useId, useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import type { IssueRowData, PipelineStep, StepStatus } from "../api/types";
import { PAGES } from "../shell/pages";
import { Alert } from "./Alert";
import { Button, ExternalLinkButton } from "./Button";
import styles from "./ComponentGallery.module.css";
import { ConfirmDialog } from "./ConfirmDialog";
import { Dialog } from "./Dialog";
import { EmptyState } from "./EmptyState";
import { FilterBar } from "./FilterBar";
import { IssueTable } from "./IssueTable";
import { KpiCard } from "./KpiCard";
import { LiveTimer } from "./LiveTimer";
import { MetaLine } from "./MetaLine";
import { Pagination } from "./Pagination";
import { PeriodPicker } from "./PeriodPicker";
import { PIPELINE_EXAMPLES, PIPELINE_NOW } from "./pipelineExamples";
import { Select } from "./Select";
import { StageLabel, STAGE_LABELS } from "./StageLabel";
import { StageProgress } from "./StageProgress";
import { StateBlock } from "./StateBlock";
import { StatusLine } from "./StatusLine";
import { Stepper } from "./Stepper";
import { PILL_LABELS, StatusPill, type PillState } from "./StatusPill";
import { useToast } from "./Toast";
import { useFilterParams, type PresetPeriod } from "./useFilterParams";

const ESTADOS = Object.keys(PILL_LABELS) as PillState[];
const PRESETS: PresetPeriod[] = ["today", "week", "14d"];
const LINEAR = "https://linear.app";
const GITHUB = "https://github.com";

// Dados de exemplo, com um "agora" fixo para o tempo relativo não mudar.
const AGORA = new Date("2026-12-10T12:00:00Z");
// Antes de LINHAS: etapas() roda na carga do módulo.
const ETAPAS: PipelineStep["stage"][] = ["plan", "implement", "review", "done"];

const LINHAS: IssueRowData[] = [
  linha("ATL-157", "Bulk invite members from CSV", "implement", "running", [2, 5], 82410, 3.12, "2026-12-10T11:58:00Z"),
  linha("COM-89", "Fix checkout timeout", "implement", "waiting", [3, 5], 124602, 8.4, "2026-12-08T12:00:00Z"),
  linha("INF-60", "Cache Docker layers in CI", "plan", "idle", null, 21388, 0.94, "2026-12-10T11:56:00Z"),
  linha("ATL-135", "Fix invitation expiry", "done", "merged", [2, 5], 81200, 0.57, "2026-12-10T11:00:00Z"),
];

function linha(
  identifier: string,
  title: string,
  stage: string,
  state: string,
  tentativa: [number, number] | null,
  total: number,
  cost_usd: number,
  updated_at: string,
): IssueRowData {
  const [attempt, attempt_limit] = tentativa ?? [null, null];
  return { identifier, title, url: null, stage, state, attempt, attempt_limit, tokens: { total, cost_usd }, updated_at, steps: etapas(stage, state) };
}

// Quatro etapas coerentes com a linha: anteriores done, atual com o status do estado, futuras not_started.
function etapas(stage: string, state: string): PipelineStep[] {
  const atual = ETAPAS.indexOf(stage as PipelineStep["stage"]);
  const statusAtual: StepStatus = state === "merged" ? "done" : state === "running" || state === "waiting" || state === "failed" || state === "stopped" ? state : "not_started";
  return ETAPAS.map((etapa, i) => ({
    stage: etapa,
    status: i < atual ? "done" : i === atual ? statusAtual : "not_started",
    duration_s: null,
    attempt: null,
    attempt_limit: null,
    started_at: null,
    finished_at: null,
  }));
}

function Secao({ titulo, children }: { titulo: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className={styles.section} aria-labelledby={id}>
      <h2 id={id} className={styles.heading}>
        {titulo}
      </h2>
      {children}
    </section>
  );
}

// Página de exemplo dos componentes base (PER-56), em /components. Sem item na sidebar.
export function ComponentGallery() {
  return (
    <>
      <h1 className={styles.title}>Components</h1>
      <Botoes />
      <Secao titulo="Status">
        <div className={styles.row}>
          {ESTADOS.map((e) => (
            <StatusPill key={e} state={e} attempt={e === "running" ? { n: 3, limit: 5 } : null} />
          ))}
        </div>
      </Secao>
      <Secao titulo="Stage">
        <div className={styles.row}>
          {Object.keys(STAGE_LABELS).map((e) => (
            <StageLabel key={e} stage={e} />
          ))}
        </div>
      </Secao>
      <Pipeline />
      <Secao titulo="Live timer">
        <LiveTimer seconds={272} />
      </Secao>
      <Cards />
      <Tabela />
      <Filtros />
      <Paginacao />
      <Dialogos />
      <DialogoGenerico />
      <Toasts />
      <Alertas />
      <Secao titulo="Empty state">
        <div className={styles.center}>
          <EmptyState
            title="No issues yet"
            description="Add the Feature or Bug label to an issue in this project to start planning."
            action={<ExternalLinkButton href={LINEAR}>Open in Linear</ExternalLinkButton>}
          />
        </div>
      </Secao>
    </>
  );
}

function Botoes() {
  return (
    <Secao titulo="Buttons">
      <div className={styles.row}>
        <Button variant="primary">Primary</Button>
        <Button>Secondary</Button>
        <Button variant="danger">Danger</Button>
        <Button variant="ghost">Ghost</Button>
        <Button variant="primary" disabled>
          Disabled
        </Button>
        <ExternalLinkButton href={LINEAR}>Open in Linear</ExternalLinkButton>
      </div>
      <div className={styles.row}>
        <Button variant="primary" size="small">
          Primary small
        </Button>
        <Button size="small">Secondary small</Button>
        <Button variant="danger" size="small">
          Danger small
        </Button>
        <Button variant="ghost" size="small">
          Ghost small
        </Button>
      </div>
    </Secao>
  );
}

function Pipeline() {
  return (
    <Secao titulo="Pipeline">
      {Object.values(PIPELINE_EXAMPLES).map((issue) => (
        <div key={issue.identifier} className={styles.pipelinePanel}>
          <div className={styles.pipelineHeader}>
            <span className={styles.identifier}>{issue.identifier}</span>
            <StageProgress steps={issue.steps} state={issue.state} />
            <span className={styles.pipelineStatus}>
              <StageLabel stage={issue.stage} />
              <StatusLine state={issue.state} />
            </span>
          </div>
          <Stepper issue={issue} now={PIPELINE_NOW} />
          <StateBlock issue={issue} />
          <MetaLine issue={issue} />
        </div>
      ))}
    </Secao>
  );
}

function Cards() {
  return (
    <Secao titulo="KPI cards">
      <div className={styles.cards}>
        <KpiCard label="Active issues" value="12" trend="up" detail="3 vs last week" />
        <KpiCard label="Merged this week" value={null} detail="Live state unavailable" />
        <KpiCard label="Est. cost (7d)" value="$412.80" trend="down" detail="6% vs last week" />
      </div>
      <div className={styles.cards}>
        <KpiCard variant="total" label="Total time" value="4m 32s" detail="since Nov 26, 14:27" />
        <KpiCard variant="total" label="Estimated cost" value="$0.84" detail="8 AI sessions · 7 Claude, 1 Codex" />
      </div>
      <div className={styles.cards}>
        <KpiCard variant="stat" label="Merged issues" value="18" detail="+4 vs previous 14 days" />
        <KpiCard variant="stat" label="Median cycle time" value="3h 12m" trend="down" detail="53m vs previous 14 days" />
      </div>
    </Secao>
  );
}

function Tabela() {
  const navigate = useNavigate();
  return (
    <Secao titulo="Issue table">
      <div className={styles.panel}>
        <IssueTable
          rows={LINHAS}
          now={AGORA}
          renderProgress={(row) => <StageProgress steps={row.steps} state={row.state} />}
          onOpen={(ref) => navigate(`${PAGES.executions.path}/${ref}`)}
          renderActions={(row) =>
            row.state === "waiting" && (
              <>
                <Button variant="primary">Answer</Button>
                <Button variant="danger">Stop</Button>
                <ExternalLinkButton href={GITHUB}>View PR</ExternalLinkButton>
              </>
            )
          }
        />
      </div>
    </Secao>
  );
}

function Filtros() {
  const { filters, setFilter, setPeriod } = useFilterParams({ defaultPeriod: "14d", presets: PRESETS, states: ESTADOS });
  return (
    <Secao titulo="Filters">
      <FilterBar period={<PeriodPicker value={filters.period} onChange={setPeriod} presets={PRESETS} />}>
        <Select
          label="Status"
          allLabel="All statuses"
          options={ESTADOS.map((e) => ({ value: e, label: PILL_LABELS[e] }))}
          value={filters.state}
          onChange={(v) => setFilter("state", v)}
        />
        <Select
          label="Type"
          allLabel="All types"
          options={[
            { value: "feature", label: "Feature" },
            { value: "bug", label: "Bug" },
          ]}
          value={filters.type}
          onChange={(v) => setFilter("type", v)}
        />
      </FilterBar>
    </Secao>
  );
}

function Paginacao() {
  const [page, setPage] = useState(1);
  return (
    <Secao titulo="Pagination">
      <div className={styles.panel}>
        <Pagination page={page} pageSize={9} total={42} onPageChange={setPage} />
      </div>
    </Secao>
  );
}

function Dialogos() {
  const [aberto, setAberto] = useState<"stop" | "merge" | null>(null);
  const fechar = () => setAberto(null);
  return (
    <Secao titulo="Confirm dialog">
      <div className={styles.row}>
        <Button variant="danger" onClick={() => setAberto("stop")}>
          Stop COM-89
        </Button>
        <Button onClick={() => setAberto("merge")}>Approve merge</Button>
      </div>
      <ConfirmDialog
        open={aberto === "stop"}
        title="Stop COM-89?"
        description="Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume."
        confirmLabel="Stop"
        tone="danger"
        onConfirm={fechar}
        onCancel={fechar}
      />
      <ConfirmDialog
        open={aberto === "merge"}
        title="Approve merge of COM-89?"
        description="The review approved this PR, but it changes sensitive files:"
        confirmLabel="Approve merge"
        tone="primary"
        onConfirm={fechar}
        onCancel={fechar}
      >
        <ConfirmDialog.MonoList items={["CLAUDE.md", ".factory.toml"]} />
        <p className={styles.mergeNote}>
          Merges commit <code className={styles.sha}>a1b2c3d</code> with squash.
        </p>
      </ConfirmDialog>
    </Secao>
  );
}

function DialogoGenerico() {
  const [aberto, setAberto] = useState(false);
  const id = useId();
  const fechar = () => setAberto(false);
  return (
    <Secao titulo="Dialog">
      <div className={styles.row}>
        <Button onClick={() => setAberto(true)}>Open dialog</Button>
      </div>
      <Dialog
        open={aberto}
        onClose={fechar}
        width={560}
        labelledBy={`${id}-title`}
        footer={
          <>
            <Button onClick={fechar}>Cancel</Button>
            <Button variant="primary" onClick={fechar}>
              Done
            </Button>
          </>
        }
      >
        <div className={styles.dialogHeader}>
          <h2 id={`${id}-title`} className={styles.dialogTitle}>
            Example dialog
          </h2>
          <button type="button" className={styles.dialogClose} aria-label="Close" onClick={fechar}>
            ×
          </button>
        </div>
        <p className={styles.dialogText}>Free content goes here, with a footer for the actions.</p>
        <label className={styles.dialogField}>
          Name
          <input className={styles.dialogInput} />
        </label>
      </Dialog>
    </Secao>
  );
}

function Toasts() {
  const { show } = useToast();
  const semEfeito = () => {};
  return (
    <Secao titulo="Toast">
      <div className={styles.row}>
        <Button onClick={() => show({ kind: "saved", message: "Saved", action: { label: "Undo", onClick: semEfeito } })}>
          Show saved toast
        </Button>
        <Button
          onClick={() =>
            show({
              kind: "error",
              message: "Couldn't save. Check your connection.",
              action: { label: "Retry", onClick: semEfeito },
            })
          }
        >
          Show error toast
        </Button>
        <Button
          onClick={() =>
            show({ kind: "saved", message: "Failover turned off", action: { label: "Undo", onClick: semEfeito } })
          }
        >
          Show failover toast
        </Button>
      </div>
    </Secao>
  );
}

function Alertas() {
  return (
    <Secao titulo="Alerts">
      <Alert tone="info" title="Info alert" description="A short description of what happened and what to do." />
      <Alert tone="success" title="Success alert" description="A short description of what happened and what to do." />
      <Alert tone="attention" title="Attention alert" description="A short description of what happened and what to do." />
      <Alert
        tone="danger"
        title="Temporal is unreachable."
        description="Live state is unavailable; costs and history still load from the database."
      />
    </Secao>
  );
}
