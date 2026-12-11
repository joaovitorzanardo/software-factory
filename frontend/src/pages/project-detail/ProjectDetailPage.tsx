import { Link, useNavigate, useParams } from "react-router";
import { ApiError, apiGet, UnauthorizedError } from "../../api/client";
import { usePolling } from "../../api/usePolling";
import { useAuth } from "../../auth/AuthContext";
import { Alert } from "../../components/Alert";
import { Button, ExternalLinkButton } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { IssueTable } from "../../components/IssueTable";
import { StageProgress } from "../../components/StageProgress";
import { executionPath, PAGES } from "../../shell/pages";
import { AboutPanel } from "./AboutPanel";
import { PerformanceCards } from "./PerformanceCards";
import styles from "./ProjectDetailPage.module.css";
import { ProjectHeaderView } from "./ProjectHeader";
import { StageSpendPanel } from "./StageSpendPanel";
import type { About, ProjectDetailResponse, UpNext } from "./types";
import { UpNextPanel } from "./UpNextPanel";

const POLLING_MS = 30_000;

// Seção ausente na resposta (não vazia): os painéis mostram a mensagem de indisponível ou "—".
const UP_NEXT_INDISPONIVEL: UpNext = { available: false, reason: "unavailable", fetched_at: null, total: null, items: [] };
const ABOUT_VAZIO: About = { description: null, links: { linear: null, repo: null }, test_command: null, labels: [] };

// Erro de carga marcado com o id do projeto: o usePolling guarda o último erro até uma
// carga dar certo, e ele não vale para o projeto seguinte.
class LoadError {
  constructor(
    readonly id: string,
    readonly cause: unknown,
  ) {}
}

// Enquanto carrega, o título é o id da URL (o mesmo que o breadcrumb mostra).
function Placeholders({ id }: { id: string }) {
  return (
    <div role="status" aria-label="Loading project" className={styles.carregando}>
      <h1 className={styles.phTitulo}>{id}</h1>
      <div className={styles.phCabecalho} />
      <div className={styles.phCards}>
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className={styles.phCard} />
        ))}
      </div>
      <div className={styles.corpo}>
        <div className={styles.phPainel} />
        <div className={styles.lateral}>
          <div className={styles.phPainel} />
          <div className={styles.phPainel} />
        </div>
      </div>
    </div>
  );
}

export function ProjectDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { authEpoch } = useAuth();

  // `id` vai junto dos dados para saber de qual projeto eles são.
  const { data, error, reload } = usePolling(
    async (signal) => {
      try {
        const body = await apiGet<ProjectDetailResponse>(`/api/projects/${encodeURIComponent(id)}?period=14d`, signal);
        return { id, body };
      } catch (e) {
        throw new LoadError(id, e);
      }
    },
    POLLING_MS,
    [id, authEpoch],
  );

  const falha = error instanceof LoadError && error.id === id ? error.cause : null;
  const naoEncontrado = falha instanceof ApiError && falha.status === 404;
  const sessaoExpirada = falha instanceof UnauthorizedError;
  const falhou = falha !== null && !sessaoExpirada && !naoEncontrado;
  const dados = data?.id === id ? data.body : null;
  const carregando = dados === null && falha === null;

  const retry = (
    <Button size="small" onClick={reload}>
      Retry
    </Button>
  );

  if (naoEncontrado && !dados) {
    return (
      <div className={styles.vazio}>
        <EmptyState
          title="Project not found"
          description="This project isn't connected to the factory."
          action={
            <Link className={styles.botao} to={PAGES.projects.path}>
              All projects
            </Link>
          }
        />
      </div>
    );
  }

  return (
    <>
      {falhou &&
        (dados ? (
          <Alert tone="attention" title="Couldn't refresh project" description="Showing the last loaded data." action={retry} />
        ) : (
          <Alert tone="danger" title="Couldn't load project" description="Check that the factory API is running." action={retry} />
        ))}
      {dados && !dados.temporal_available && (
        <Alert tone="attention" title="Can't reach Temporal" description="Running counts and issue status are unavailable." />
      )}
      {dados?.truncated && (
        <Alert tone="info" title="Some runs aren't counted" description="There are too many runs in this period." />
      )}

      {carregando && <Placeholders id={id} />}

      {dados && (
        <>
          <ProjectHeaderView header={dados.header} />
          {dados.empty ? (
            <div className={styles.vazio}>
              <EmptyState
                title="No issues yet"
                description="Add the Feature or Bug label to an issue in this project to start planning."
                action={dados.header.url ? <ExternalLinkButton href={dados.header.url} arrow={false}>Open in Linear</ExternalLinkButton> : undefined}
              />
            </div>
          ) : (
            <>
              {dados.performance && <PerformanceCards performance={dados.performance} />}
              <div className={styles.corpo}>
                <UpNextPanel upNext={dados.up_next ?? UP_NEXT_INDISPONIVEL} linearUrl={dados.header.url} />
                <div className={styles.lateral}>
                  <AboutPanel about={dados.about ?? ABOUT_VAZIO} name={dados.header.name} prefix={dados.header.prefix} />
                  {dados.where_time_and_money_go && <StageSpendPanel stages={dados.where_time_and_money_go} />}
                </div>
              </div>
              <section className={styles.recentes}>
                <h2 className={styles.titulo}>Recent issues</h2>
                {dados.recent && dados.recent.length > 0 ? (
                  <IssueTable
                    rows={dados.recent}
                    tokenStyle="compact"
                    renderProgress={(r) => <StageProgress steps={r.steps} state={r.state} />}
                    onOpen={(ref) => navigate(executionPath(ref))}
                  />
                ) : (
                  <EmptyState title="No recent issues" description="Issues that run in this project show up here." />
                )}
              </section>
            </>
          )}
        </>
      )}

      {dados && !dados.empty && (
        <footer className={styles.rodape}>
          <span>Stats cover issues merged by the factory in the selected period.</span>
          <a href="https://linear.app" target="_blank" rel="noopener noreferrer">
            Issue tracking powered by Linear ↗
          </a>
        </footer>
      )}
    </>
  );
}
