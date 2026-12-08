from dataclasses import dataclass
from enum import StrEnum
from typing import Any

# Status do Linear procurados por nome (case-insensitive) no time da issue.
STATE_TODO = "To Do"
STATE_IN_PLANNING = "In Planning"
STATE_IN_PROGRESS = "In Progress"
STATE_IN_REVIEW = "In Review"
STATE_DONE = "Done"
# Pausa (PER-36): mover para este status interrompe a etapa rodando; To Do retoma.
STATE_PAUSED = "Paused"


@dataclass(frozen=True)
class SplitLimits:
    """Limites do plano acima dos quais a factory propõe dividir a issue (PER-50); 0 desliga."""

    max_tasks: int = 0
    max_files: int = 0

    @property
    def enabled(self) -> bool:
        return self.max_tasks > 0 or self.max_files > 0


@dataclass(frozen=True)
class StageBudget:
    """Orçamento de uma execução de etapa (PER-49): US$ por etapa e fatia (0 a 1) da janela de 5h.

    0 desliga cada limite.
    """

    plan_usd: float = 0.0
    implement_usd: float = 0.0
    review_usd: float = 0.0
    window_share: float = 0.0

    def usd_for(self, stage: str) -> float:
        return {
            "plan": self.plan_usd,
            "implement": self.implement_usd,
            "review": self.review_usd,
        }.get(stage, 0.0)

    def enabled_for(self, stage: str) -> bool:
        return self.usd_for(stage) > 0 or self.window_share > 0


@dataclass(frozen=True)
class StageSpendRequest:
    workflow_id: str
    run_id: str


@dataclass(frozen=True)
class StageSpend:
    """Gasto da execução: custo conhecido somado e a maior fatia da janela de 5h, com o provedor."""

    cost_usd: float = 0.0
    share: float = 0.0
    share_provider: str = ""


@dataclass(frozen=True)
class RepoTarget:
    repo: str  # owner/repo
    test_command: str
    # FACTORY_CONFIRM_SENSITIVE_FILES do worker, gravado no histórico de cada execução (nunca lido
    # do repo alvo). False: review aprovada com arquivo sensível faz o merge sem perguntar.
    confirm_sensitive_files: bool = True
    # FACTORY_SPLIT_MAX_TASKS/FACTORY_SPLIT_MAX_FILES do worker (PER-50); default desligado para
    # históricos anteriores.
    split_limits: SplitLimits = SplitLimits()
    # FACTORY_BUDGET_* do worker (PER-49); default desligado para históricos anteriores.
    budget: StageBudget = StageBudget()
    # Branch default do repo (PER-26); "" = desconhecida (históricos anteriores).
    default_branch: str = ""


# Estados da PR gravados em `issues.pr_state` (PER-26) e método de merge usado pela factory.
PR_OPEN = "open"
PR_MERGED = "merged"
PR_CLOSED = "closed"
MERGE_METHOD_SQUASH = "squash"


@dataclass(frozen=True)
class PullRecord:
    """PR de uma issue a gravar em `issues` (PER-26)."""

    issue_id: str
    url: str
    state: str
    merge_sha: str = ""
    merge_method: str = ""


@dataclass(frozen=True)
class IssueRecordRequest:
    """Pedido de gravação dos metadados da issue (PER-26).

    `blocked_by`: `None` não mexe, tupla vazia limpa, com itens grava a lista."""

    issue_id: str
    target: RepoTarget | None = None
    blocked_by: tuple[str, ...] | None = None
    started: bool = False


@dataclass(frozen=True)
class RepoResolution:
    target: RepoTarget | None = None
    problem: str = ""  # motivo (pt-BR) de não ter resolvido o repo


@dataclass(frozen=True)
class PlanIssueInput:
    issue_id: str
    identifier: str
    title: str
    description: str | None
    url: str | None


@dataclass(frozen=True)
class PlanRequest:
    sandbox_id: str
    issue: PlanIssueInput
    # Limites do worker (PER-50): ligados, o prompt pede a seção `## Divisão proposta`.
    split_limits: SplitLimits = SplitLimits()


@dataclass(frozen=True)
class CommitPlanRequest:
    sandbox_id: str
    identifier: str
    target: RepoTarget


@dataclass(frozen=True)
class PlanResult:
    identifier: str
    plan: str = ""
    sandbox_id: str = ""
    branch: str = ""
    # Identifiers dos bloqueadores abertos; vazio no caminho normal.
    blocked: tuple[str, ...] = ()
    # Retomada (PER-36): etapa da issue já planejada (In Progress ou In Review), sem replanejar;
    # a issue só é movida para ela se estava em To Do. Vazio no caminho normal.
    resumed: str = ""
    # URL da PR de factory/<ID> já mergeada: a issue já foi entregue, não move nem planeja.
    delivered: str = ""
    # A issue saiu de In Planning durante a espera do limite de uso ou a pergunta: parou sem
    # mover (com o plano, se a pergunta era a da divisão).
    stopped: bool = False
    # Divisão (PER-50): identifiers das sub-issues criadas; a issue-mãe fica em In Planning.
    split: tuple[str, ...] = ()


@dataclass(frozen=True)
class SubIssue:
    """Sub-issue criada pela divisão do plano (PER-50); `state` é o nome do status atual."""

    issue_id: str
    identifier: str
    url: str
    state: str


@dataclass(frozen=True)
class SubIssueRequest:
    parent_issue_id: str
    new_issue_id: str  # UUID v4 determinístico (`plan_split.sub_issue_id`)
    title: str
    description: str


@dataclass(frozen=True)
class BlocksRelationRequest:
    blocker_id: str
    blocked_id: str


@dataclass(frozen=True)
class AttachLinkRequest:
    issue_id: str
    url: str
    title: str
    subtitle: str


@dataclass(frozen=True)
class MoveIssueRequest:
    issue_id: str
    to_state: str
    # Guarda: só move se o status atual for este.
    from_state: str | None = None
    # Status que precisam existir no time, validados antes de mover ou pular (falha cedo).
    require_states: tuple[str, ...] = ()


@dataclass(frozen=True)
class PullRequestRequest:
    identifier: str
    title: str
    url: str | None
    target: RepoTarget


@dataclass(frozen=True)
class CloneBranchRequest:
    sandbox_id: str
    identifier: str
    target: RepoTarget
    # Clone completo (resolução de conflito): o raso pode não alcançar o merge-base.
    full_history: bool = False


@dataclass(frozen=True)
class CloneRepoRequest:
    sandbox_id: str
    target: RepoTarget


@dataclass(frozen=True)
class RunTestsRequest:
    sandbox_id: str
    target: RepoTarget
    round: int | None = None  # tentativa de correção/rodada da review; None = inicial


@dataclass(frozen=True)
class BranchRequest:
    identifier: str
    target: RepoTarget


@dataclass(frozen=True)
class Clarification:
    question: str
    answer: str


@dataclass(frozen=True)
class ImplementRequest:
    sandbox_id: str
    issue: PlanIssueInput
    target: RepoTarget
    # Respostas da pessoa (ex.: depois de uma sessão bloqueada), levadas ao prompt.
    clarifications: tuple[Clarification, ...] = ()


@dataclass(frozen=True)
class Denial:
    """Ferramenta que o Claude Code negou na sessão (`permission_denials` do evento result)."""

    tool: str
    # Arquivo alvo, relativo ao repo quando dentro dele; None quando não há (ex.: Bash).
    path: str | None = None


def format_denials(denied: tuple[Denial, ...]) -> str:
    return ", ".join(f"`{d.tool}` em `{d.path}`" if d.path else f"`{d.tool}`" for d in denied)


@dataclass(frozen=True)
class SessionResult:
    """Resultado de uma sessão do Claude que escreve código: resumo (curto, sem segredos) e
    negativas de permissão, que aparecem mesmo com o subtipo `success`."""

    summary: str
    denied: tuple[Denial, ...] = ()

    @property
    def permission_denied(self) -> bool:
        return bool(self.denied)


@dataclass(frozen=True)
class TestRunResult:
    passed: bool
    # Fim da saída (stdout + stderr) do comando de testes.
    output: str
    # Vermelho (PER-49): testes citados na saída e assinatura da falha; vazios no verde.
    failed_tests: tuple[str, ...] = ()
    signature: str = ""


@dataclass(frozen=True)
class ProviderAvailabilityRequest:
    """O limite que acabou de acontecer (dos `details` do erro); vale mesmo se não foi gravado."""

    failed_provider: str | None
    failed_reason: str
    failed_resets_at: int | None


@dataclass(frozen=True)
class ProviderAvailability:
    """Provedor elegível agora (PER-41): espelho serializável de `ProviderChoice`."""

    provider: str | None
    failover_from: str | None
    resets_at: int | None
    credit_retry: bool
    blocked: tuple[str, ...]


@dataclass(frozen=True)
class StopSessionRequest:
    """Encerra o processo da IA no sandbox antes do checkpoint de uma sessão interrompida."""

    sandbox_id: str


@dataclass(frozen=True)
class CommitImplementationRequest:
    sandbox_id: str
    identifier: str
    # Commit clonado de factory/<ID>: HEAD igual a ele = Claude não mudou nada.
    base_sha: str
    target: RepoTarget
    # Vazio: "feat: implementa <ID>".
    message: str = ""
    # False: sem mudanças devolve a branch sem push (checkpoint opcional).
    require_changes: bool = True


@dataclass(frozen=True)
class FixAttempt:
    number: int
    analysis: str
    # Saída dos testes depois da correção.
    test_output: str
    # Diagnóstico da sessão de correção: resumo final, negativas e se mudou algum arquivo.
    summary: str = ""
    denied: tuple[Denial, ...] = ()
    changed: bool = True
    # Assinatura da falha dos testes depois da correção (PER-49); "" nunca casa.
    signature: str = ""


@dataclass(frozen=True)
class AnalyzeRequest:
    sandbox_id: str
    issue: PlanIssueInput
    test_output: str
    target: RepoTarget
    attempts: tuple[FixAttempt, ...] = ()
    clarifications: tuple[Clarification, ...] = ()


@dataclass(frozen=True)
class FixAnalysis:
    analysis: str
    plan: str | None = None
    # Preenchida = decisão grande; plan fica None.
    question: str | None = None


@dataclass(frozen=True)
class FixRequest:
    sandbox_id: str
    issue: PlanIssueInput
    analysis: str
    plan: str
    target: RepoTarget
    clarifications: tuple[Clarification, ...] = ()
    # Tentativa de correção (1, 2, ...): rodada da sessão no banco de tokens (PER-45). 0 = payload
    # de antes do deploy, grava rodada nula.
    attempt: int = 0


@dataclass(frozen=True)
class CommentRequest:
    issue_id: str
    # UUID gerado pelo chamador: idempotência (post_comment cria uma vez; upsert_comment edita).
    comment_id: str
    body: str


@dataclass(frozen=True)
class UsageReportRequest:
    issue_id: str
    # Com final, o comentário inclui a linha de total.
    final: bool = False


@dataclass(frozen=True)
class HumanAnswer:
    # Id do comentário da pergunta (parentId do reply).
    question_id: str
    comment_id: str
    body: str


class EventLevel(StrEnum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class EventKind(StrEnum):
    QUESTION = "question"
    ANSWER = "answer"
    FAILURE = "failure"
    STOPPED = "stopped"
    MERGED = "merged"


class QuestionReason(StrEnum):
    DECISION = "decision"
    FIX_LIMIT = "fix_limit"
    SENSITIVE_MERGE = "sensitive_merge"
    MERGE_CONFLICT = "merge_conflict"
    MERGE_BLOCKED = "merge_blocked"
    BLOCKED = "blocked"
    BUDGET = "budget"
    INTERRUPTED = "interrupted"
    SPLIT = "split"


# Tetos (em caracteres) do texto curto e do detalhe de um evento (PER-18).
EVENT_TEXT_CAP = 2000
EVENT_DETAIL_CAP = 8000


@dataclass(frozen=True)
class ExecutionEvent:
    """Evento da execução de uma issue (PER-18): pergunta, resposta, falha, parada ou merge."""

    key: str
    issue_id: str
    workflow_id: str
    run_id: str | None
    level: str
    kind: str
    text: str
    created_at: str
    activity: str | None = None
    detail: str | None = None
    reason: str | None = None
    comment_id: str | None = None
    expires_at: str | None = None
    files: tuple[str, ...] = ()
    sha: str | None = None
    question_key: str | None = None


OUTCOME_PR_OPENED = "pr_opened"
OUTCOME_NO_PLAN = "no_plan"
OUTCOME_SKIPPED = "skipped"
OUTCOME_STOPPED = "stopped"
OUTCOME_MERGED = "merged"
OUTCOME_NO_PR = "no_pr"
# Outcomes de PER-27 (search attribute FactoryOutcome).
OUTCOME_PLANNED = "planned"
OUTCOME_BLOCKED = "blocked"
OUTCOME_RESUMED = "resumed"
OUTCOME_DELIVERED = "delivered"
OUTCOME_SPLIT = "split"
OUTCOME_FAILED = "failed"
OUTCOME_PAUSED = "paused"
OUTCOME_CANCELED = "canceled"


@dataclass(frozen=True)
class ImplementResult:
    identifier: str
    outcome: str
    pr_url: str | None = None


REVIEW_DECISIONS = ("fix", "issue", "note", "reject", "ask")
REVIEW_SEVERITIES = ("critical", "important", "minor")
REVIEW_LENSES = ("correctness", "security")


@dataclass(frozen=True)
class RollbackResult:
    """O que o rollback de factory/<ID> desfez (campos vazios = nada a desfazer)."""

    closed_pull: str = ""
    # PR já mergeada: o rollback não a desfaz, só a relata.
    merged_pull: str = ""
    branch_deleted: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.closed_pull or self.merged_pull or self.branch_deleted)


@dataclass(frozen=True)
class CancelResult:
    identifier: str
    # Workflow ids interrompidos.
    stopped: tuple[str, ...] = ()
    rollback: RollbackResult | None = None
    # Motivo de não ter limpado o repo (repo não resolvido).
    problem: str = ""


@dataclass(frozen=True)
class PauseResult:
    identifier: str
    # Workflow ids interrompidos.
    stopped: tuple[str, ...] = ()


# Resultado do merge da branch default em factory/<ID> (`sync_branch`).
SYNC_MERGED = "merged"
SYNC_UP_TO_DATE = "up_to_date"
SYNC_CONFLICT = "conflict"


@dataclass(frozen=True)
class SyncResult:
    status: str  # SYNC_*
    # Branch default do repo, mergeada em factory/<ID>.
    base_branch: str = ""
    # Commit de merge criado (só em SYNC_MERGED).
    head_sha: str = ""


@dataclass(frozen=True)
class ResolveConflictsRequest:
    sandbox_id: str
    issue: PlanIssueInput
    target: RepoTarget
    base_branch: str
    clarifications: tuple[Clarification, ...] = ()


@dataclass(frozen=True)
class ConflictResolution:
    # Arquivos em conflito depois do `git merge --no-commit` (vazio: merge limpo, sem Claude).
    conflicted: tuple[str, ...] = ()
    # O que sobrou sem resolver (vazio = pronto para o commit do merge).
    unresolved: tuple[str, ...] = ()
    # None quando não houve sessão do Claude.
    session: SessionResult | None = None


@dataclass(frozen=True)
class PullInfo:
    number: int
    url: str
    head_sha: str
    base_ref: str
    # Merge-base entre base_ref e head (compare API).
    base_sha: str


@dataclass(frozen=True)
class ReviewFinding:
    lens: str
    severity: str
    file: str
    line: int | None
    title: str
    detail: str
    decision: str
    reason: str
    # Trecho/raciocínio do revisor que sustenta o achado (vem do relatório da lente).
    evidence: str = ""


def finding_key(f: Any) -> str:
    """Chave do achado em `follow_ups`; achados iguais (na rodada ou em rodadas seguintes)
    viram uma issue só. Sem a linha: uma correção que desloca o código não duplica a issue.
    Aceita qualquer objeto com `lens`, `file` e `title`."""
    return f"{f.lens}:{f.file}:{f.title}"


@dataclass(frozen=True)
class ReviewRound:
    number: int
    summary: str
    findings: tuple[ReviewFinding, ...] = ()
    # Resumo da sessão de correção (o que corrigiu e o que não, e por quê).
    fix_notes: str = ""
    # Sha do HEAD que esta rodada revisou; vazio se não houve review de fato (histórico antigo).
    reviewed_sha: str = ""


@dataclass(frozen=True)
class ReviewRequest:
    sandbox_id: str
    issue: PlanIssueInput
    base_sha: str
    target: RepoTarget
    history: tuple[ReviewRound, ...] = ()
    clarifications: tuple[Clarification, ...] = ()
    # Sha revisado na rodada anterior; não vazio = rodada seguinte (régua mais dura, delta).
    previous_sha: str = ""


@dataclass(frozen=True)
class ReviewReport:
    summary: str
    findings: tuple[ReviewFinding, ...]
    # Preenchido pela activity a partir do diff (não pelo LLM): exige confirmação do merge.
    sensitive_files: tuple[str, ...] = ()
    # Sha anterior quando a review ficou restrita ao delta; vazio = review completa.
    delta_base: str = ""
    # True quando a lente de security foi pulada (delta sem superfície de risco).
    security_skipped: bool = False


@dataclass(frozen=True)
class ReviewFixRequest:
    sandbox_id: str
    issue: PlanIssueInput
    round: int
    findings: tuple[ReviewFinding, ...]
    target: RepoTarget
    clarifications: tuple[Clarification, ...] = ()


@dataclass(frozen=True)
class MergeRequest:
    identifier: str
    title: str
    number: int
    head_sha: str
    target: RepoTarget


@dataclass(frozen=True)
class MergeResult:
    merged: bool
    head_changed: bool = False
    reason: str = ""
    # Sha do commit de squash na branch default (vazio se não mergeou ou não é conhecido).
    sha: str = ""


@dataclass(frozen=True)
class CreateIssueRequest:
    origin_issue_id: str
    # UUID v4 gerado pelo workflow.
    new_issue_id: str
    title: str
    description: str


@dataclass(frozen=True)
class FollowUpIssue:
    identifier: str
    url: str


@dataclass(frozen=True)
class ReviewResult:
    identifier: str
    outcome: str
    pr_url: str | None = None
    # Identifiers das issues criadas.
    follow_ups: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReconcileInput:
    # Labels que disparam a factory (as mesmas do webhook).
    trigger_labels: tuple[str, ...]


@dataclass(frozen=True)
class PendingIssue:
    # KIND_PLAN, KIND_IMPLEMENT ou KIND_REVIEW (dispatch.py).
    kind: str
    issue: PlanIssueInput
    # ISO 8601 UTC, como vem do Linear: quando o evento que dispara a etapa aconteceu.
    triggered_at: str
    # Reconciliação tolera diferença de relógio (CLOCK_SKEW_TOLERANCE); o desbloqueio compara com o
    # gatilho exato (completedAt do bloqueador).
    skew_tolerance: bool = True


@dataclass(frozen=True)
class ReconcileResult:
    # Workflow ids iniciados.
    started: list[str]
    skipped: int


@dataclass(frozen=True)
class UnblockInput:
    # Issue que acabou de concluir (o bloqueador) e os labels que disparam a factory.
    issue_id: str
    trigger_labels: tuple[str, ...]


@dataclass(frozen=True)
class UnblockResult:
    # Workflow ids iniciados.
    started: list[str]
    skipped: int


@dataclass(frozen=True)
class UsageAlert:
    """Janela de uso da assinatura do provedor de IA que passou do limiar de aviso."""

    window: str
    utilization: float
    resets_at: int  # epoch em segundos
    source: str = ""  # <workflow_id>/<activity> que detectou
    provider: str = "claude"


@dataclass(frozen=True)
class Blocker:
    """Issue que bloqueia outra (relação `blocks` do Linear) e ainda não foi concluída."""

    identifier: str
    title: str
    state: str
    url: str | None
