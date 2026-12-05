import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, FailureError
from temporalio.workflow import ActivityCancellationType

from software_factory.orchestration.cancellation import is_cancellation, raise_if_cancelled

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.event_reporting import record_event, record_failure
    from software_factory.orchestration.issue_state import (
        plan_outcome,
        publish_outcome,
        publish_start,
    )
    from software_factory.orchestration.metadata_reporting import record_issue
    from software_factory.orchestration.models import (
        OUTCOME_CANCELED,
        OUTCOME_FAILED,
        STATE_IN_PLANNING,
        STATE_IN_PROGRESS,
        STATE_IN_REVIEW,
        STATE_TODO,
        AttachLinkRequest,
        Blocker,
        BlocksRelationRequest,
        BranchRequest,
        CloneRepoRequest,
        CommentRequest,
        CommitPlanRequest,
        EventKind,
        EventLevel,
        HumanAnswer,
        MoveIssueRequest,
        PlanIssueInput,
        PlanRequest,
        PlanResult,
        PullInfo,
        QuestionReason,
        RepoTarget,
        SubIssue,
        SubIssueRequest,
    )
    from software_factory.orchestration.dependencies import (
        blocked_comment_id,
        render_blocked_comment,
    )
    from software_factory.orchestration.plan_split import (
        DIVIDE,
        PROCEED,
        SplitPart,
        exceeds,
        parse_split_answer,
        plan_size,
        proposed_parts,
        split_done_comment,
        split_question,
        sub_issue_description,
        sub_issue_id,
    )
    from software_factory.orchestration.repo_resolution import resolve_target
    from software_factory.orchestration.token_usage import STAGE_PLAN
    from software_factory.orchestration.repos import pin_url
    from software_factory.orchestration.token_reporting import publish_token_usage
    from software_factory.orchestration.interruptions import execute_session
    from software_factory.orchestration.sessions import (  # noqa: F401 (MOVE_ISSUE_* reexportados)
        MOVE_ISSUE_RETRY,
        MOVE_ISSUE_TIMEOUT,
        SessionWorkflow,
    )

GITHUB_CHECK_TIMEOUT = timedelta(seconds=30)
GITHUB_CHECK_RETRY = RetryPolicy(maximum_attempts=5)
# Criação das sub-issues (PER-50): etapas idempotentes, então insiste por ~30 min antes de desistir;
# a resposta `dividir` já foi gasta e uma falha volta como nova pergunta.
SPLIT_STEP_RETRY = RetryPolicy(maximum_attempts=20, maximum_interval=timedelta(minutes=2))

# Etapa para a qual a retomada leva a issue, nos comentários.
RESUMED_STAGE = {STATE_IN_PROGRESS: "implementação", STATE_IN_REVIEW: "review"}


def resume_comment(identifier: str, to_state: str) -> str:
    return (
        f"**software-factory retomou {identifier} na {RESUMED_STAGE[to_state]}.**\n\n"
        f"`factory/{identifier}` já tem o plano"
        + (" e a PR aberta" if to_state == STATE_IN_REVIEW else "")
        + f": não replanejo, a issue vai para {to_state}. Antes de seguir, a branch recebe um "
        "merge da branch default."
    )


def delivered_comment(identifier: str, pull_url: str) -> str:
    return (
        f"**software-factory: {identifier} já foi entregue.** A PR {pull_url} de "
        f"`factory/{identifier}` já foi mergeada, então não replanejo nem movo a issue. "
        "Mova-a para Done, ou crie uma nova issue para mudar mais alguma coisa."
    )


@workflow.defn
class PlanIssueWorkflow(SessionWorkflow):
    """Primeiro confere os bloqueadores da issue: com algum aberto, comenta na issue (um comentário
    por issue, editado no lugar) e encerra sem mover nem criar sandbox; a reconciliação retoma
    quando o último bloqueador fecha. Sem bloqueio: move a issue para In Planning; um sandbox por issue: cria, clona, gera o plano, commita em
    factory/<issue> e sempre destrói; por fim move a issue para In Progress.

    Retomada (PER-36): issue já planejada (PR aberta ou plano em factory/<issue>) não replaneja:
    vai de To Do para In Review ou In Progress, e o webhook inicia a etapa. PR já mergeada: só
    comenta.

    Limite de uso (PER-20): a sessão de planejamento que bate o limite da conta espera o reset
    (aviso no Linear com o horário) e repete num sandbox novo; para se a issue sair de In
    Planning durante a espera. Depois de `MAX_USAGE_LIMIT_WAITS` esperas seguidas, pergunta no
    Linear (signal `human_answer`); issue planejada sem ter ido para In Planning falha nesse teto.

    Divisão (PER-50): plano acima de `target.split_limits` pergunta antes de In Progress; com
    `dividir` cria sub-issues encadeadas por `blocks` e a mãe fica em In Planning.

    Metadados (PER-26): grava os bloqueadores da issue e, depois de resolver o repo, o projeto e a
    issue (com o início).

    Em falha a issue fica no status em que estava (sem compensação)."""

    def __init__(self) -> None:
        super().__init__()

    @workflow.signal
    def human_answer(self, answer: HumanAnswer) -> None:
        self._receive_answer(answer)

    @workflow.signal
    def stop_requested(self, outcome: str) -> None:
        self._receive_stop(outcome)

    @workflow.run
    async def run(self, issue: PlanIssueInput) -> PlanResult:
        publish_start(issue.identifier, STAGE_PLAN)
        try:
            result = await self._run(issue)
        except asyncio.CancelledError:
            publish_outcome(self._stop_outcome or OUTCOME_CANCELED)
            raise
        except FailureError as error:
            if is_cancellation(error):
                publish_outcome(self._stop_outcome or OUTCOME_CANCELED)
            else:
                publish_outcome(OUTCOME_FAILED)
                await record_failure(issue.issue_id, error)
            raise
        publish_outcome(plan_outcome(result))
        await self._record_outcome(issue, result)
        return result

    async def _record_outcome(self, issue: PlanIssueInput, result: PlanResult) -> None:
        # Parada vira evento; o EventStore fecha junto a pergunta aberta do workflow.
        if result.stopped:
            await record_event(
                issue.issue_id,
                EventKind.STOPPED,
                EventLevel.INFO,
                f"A issue saiu de {STATE_IN_PLANNING}; o planejamento parou.",
            )

    async def _run(self, issue: PlanIssueInput) -> PlanResult:
        # Primeiro passo: issue bloqueada não resolve repo, não move e não cria sandbox.
        blockers: list[Blocker] = await workflow.execute_activity(
            "unfinished_blockers",
            issue.issue_id,
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=list[Blocker],
        )
        if blockers:
            await workflow.execute_activity(
                "upsert_comment",
                CommentRequest(
                    issue.issue_id,
                    blocked_comment_id(issue.issue_id),
                    render_blocked_comment(blockers),
                ),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=MOVE_ISSUE_RETRY,
            )
            workflow.logger.info(
                "%s bloqueada por %s; planejamento não começa",
                issue.identifier,
                ", ".join(b.identifier for b in blockers),
            )
            await record_issue(
                issue.issue_id, blocked_by=tuple(b.identifier for b in blockers)
            )
            return PlanResult(
                identifier=issue.identifier, blocked=tuple(b.identifier for b in blockers)
            )
        # Antes de mover: issue sem repo resolvido não sai de To Do.
        target = await resolve_target(issue)
        # Antes da retomada: issue retomada também grava projeto, repo e início; limpa o bloqueio.
        await record_issue(issue.issue_id, target=target, blocked_by=(), started=True)
        resumed = await self._resume(issue, target)
        if resumed is not None:
            return resumed
        # Só sai de To Do: issue que recebeu a label em outro status é planejada sem mover.
        # In Progress é validado já aqui para não descobrir no fim, com o plano já commitado.
        moved: bool = await workflow.execute_activity(
            "move_issue",
            MoveIssueRequest(
                issue.issue_id,
                to_state=STATE_IN_PLANNING,
                from_state=STATE_TODO,
                require_states=(STATE_IN_PROGRESS,),
            ),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=bool,
        )
        if not moved:
            workflow.logger.info("%s fora de %s; segue sem mover", issue.identifier, STATE_TODO)
        self._target = target
        # Sem In Planning a espera não confere status e o teto falha em vez de perguntar.
        state = STATE_IN_PLANNING if moved else None
        planned = await self._with_interruptions(
            issue, state, "planejamento", lambda: self._plan_once(issue, target)
        )
        if planned is None:
            workflow.logger.info(
                "%s saiu de %s durante a espera; para sem plano", issue.identifier, STATE_IN_PLANNING
            )
            await publish_token_usage(issue.issue_id)
            return PlanResult(identifier=issue.identifier, stopped=True)
        plan, branch, sandbox_id = planned
        # Pin do repo: vence o link do projeto nas próximas etapas. Falha só loga.
        try:
            await workflow.execute_activity(
                "attach_link",
                AttachLinkRequest(
                    issue_id=issue.issue_id,
                    url=pin_url(target.repo, issue.identifier),
                    title=f"factory/{issue.identifier}",
                    subtitle=target.repo,
                ),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=RetryPolicy(maximum_attempts=5),
            )
        except ActivityError as error:
            if is_cancellation(error):
                raise
            workflow.logger.warning(
                "não fixou o repo de %s na issue: %s", issue.identifier, error
            )
        await publish_token_usage(issue.issue_id)
        if moved:
            if exceeds(plan_size(plan), target.split_limits):
                split = await self._propose_split(issue, target, plan, branch, sandbox_id)
                if split is not None:
                    return split
        else:
            # Sem In Planning a espera da resposta não teria status para conferir.
            workflow.logger.info(
                "%s não passou por %s; não confere o tamanho", issue.identifier, STATE_IN_PLANNING
            )
        # Se moveu para In Planning, só sai de In Planning: não sobrescreve Canceled (nem outro
        # status posto à mão) nem dispara a implementação. Sem saber o status inicial, move sem
        # guarda.
        if not await workflow.execute_activity(
            "move_issue",
            MoveIssueRequest(
                issue.issue_id,
                to_state=STATE_IN_PROGRESS,
                from_state=STATE_IN_PLANNING if moved else None,
            ),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=bool,
        ):
            workflow.logger.info(
                "%s saiu de %s; plano commitado sem mover", issue.identifier, STATE_IN_PLANNING
            )
        return PlanResult(
            identifier=issue.identifier, plan=plan, sandbox_id=sandbox_id, branch=branch
        )

    async def _plan_once(self, issue: PlanIssueInput, target: RepoTarget) -> tuple[str, str, str]:
        """Um sandbox por sessão: cria, clona, gera o plano, commita em factory/<issue> e sempre
        destrói. Devolve (plano, branch, sandbox_id). Limite de uso ou queda do worker no
        `generate_plan`, ou nenhum provedor elegível no `create_sandbox`, levanta
        `SessionInterruption` (sem checkpoint: o push é do `commit_plan`)."""
        sandbox_id = await self._create_sandbox(issue)
        try:
            await workflow.execute_activity(
                "clone_repo",
                CloneRepoRequest(sandbox_id=sandbox_id, target=target),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
            # Duas tentativas para falhas comuns; o limite de uso é non_retryable.
            plan = await execute_session(
                "generate_plan",
                PlanRequest(
                    sandbox_id=sandbox_id, issue=issue, split_limits=target.split_limits
                ),
                result_type=str,
                start_to_close_timeout=timedelta(minutes=45),
                maximum_attempts=2,
            )
            # Pedido de cancelamento durante a activity: qualquer desfecho (até falha) cancela.
            try:
                branch: str = await workflow.execute_activity(
                    "commit_plan",
                    CommitPlanRequest(
                        sandbox_id=sandbox_id, identifier=issue.identifier, target=target
                    ),
                    start_to_close_timeout=timedelta(minutes=3),
                    retry_policy=RetryPolicy(maximum_attempts=3),
                    result_type=str,
                    # Cancelado no meio do push: espera o push terminar antes de o workflow fechar.
                    cancellation_type=ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
                )
            finally:
                raise_if_cancelled()
        finally:
            await workflow.execute_activity(
                "kill_sandbox",
                sandbox_id,
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=RetryPolicy(maximum_attempts=5),
            )
        return plan, branch, sandbox_id

    async def _propose_split(
        self, issue: PlanIssueInput, target: RepoTarget, plan: str, branch: str, sandbox_id: str
    ) -> PlanResult | None:
        """Pergunta se divide o plano grande. None: segue para In Progress (resposta `seguir` ou
        uma parte só); senão o resultado final (parou, ou sub-issues criadas)."""
        limits = target.split_limits
        parts = proposed_parts(plan, issue.title, limits)
        if len(parts) < 2:
            workflow.logger.info(
                "%s acima do limite, mas a divisão dá uma parte só; segue", issue.identifier
            )
            return None
        question = split_question(issue.identifier, plan_size(plan), limits, parts)
        prefix = ""
        while True:
            answered = await self._ask(
                issue,
                prefix + question,
                STATE_IN_PLANNING,
                reason=QuestionReason.SPLIT,
                label=f"Dividir {issue.identifier} em {len(parts)} issues",
            )
            if not answered:
                workflow.logger.info(
                    "%s saiu de %s durante a pergunta da divisão; para",
                    issue.identifier,
                    STATE_IN_PLANNING,
                )
                return PlanResult(
                    identifier=issue.identifier,
                    plan=plan,
                    sandbox_id=sandbox_id,
                    branch=branch,
                    stopped=True,
                )
            decision = parse_split_answer(self._clarifications[-1].answer)
            if decision == PROCEED:
                return None
            if decision != DIVIDE:
                prefix = "Não entendi a resposta. "
                continue
            try:
                subs = await self._create_sub_issues(issue, target, plan, parts)
                break
            except ActivityError as error:
                if is_cancellation(error):
                    raise
                # Idempotente: depois de corrigir (ex.: criar um status Backlog), `dividir` de novo
                # completa o que faltou sem duplicar.
                reason = getattr(error.cause, "message", None) or str(error)
                workflow.logger.warning(
                    "%s: falha ao criar as sub-issues: %s", issue.identifier, reason
                )
                prefix = (
                    f"Não consegui criar as sub-issues: {reason}. Corrija e responda `dividir` "
                    "de novo (o que já foi criado não se repete), ou `seguir`.\n\n"
                )
        return PlanResult(
            identifier=issue.identifier,
            plan=plan,
            sandbox_id=sandbox_id,
            branch=branch,
            split=tuple(sub.identifier for sub in subs),
        )

    async def _create_sub_issues(
        self, issue: PlanIssueInput, target: RepoTarget, plan: str, parts: list[SplitPart]
    ) -> list[SubIssue]:
        """Sub-issues em Backlog → pin do repo → `blocks` em cadeia → To Do → comentário na mãe.
        Ids determinísticos: repetir o workflow não duplica nada."""
        total = len(parts)
        subs: list[SubIssue] = []
        for n, part in enumerate(parts, start=1):
            sub: SubIssue = await workflow.execute_activity(
                "create_sub_issue",
                SubIssueRequest(
                    issue.issue_id,
                    sub_issue_id(issue.issue_id, n),
                    part.title,
                    sub_issue_description(issue, plan, part, n, total),
                ),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=SPLIT_STEP_RETRY,
                result_type=SubIssue,
            )
            subs.append(sub)
        # Sem pin a sub-issue só acharia o repo pelo projeto: falha aqui falha o workflow.
        for sub in subs:
            await workflow.execute_activity(
                "attach_link",
                AttachLinkRequest(
                    issue_id=sub.issue_id,
                    url=pin_url(target.repo, sub.identifier),
                    title=f"factory/{sub.identifier}",
                    subtitle=target.repo,
                ),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=SPLIT_STEP_RETRY,
            )
        for blocker, blocked in zip(subs, subs[1:]):
            await workflow.execute_activity(
                "create_blocks_relation",
                BlocksRelationRequest(blocker.issue_id, blocked.issue_id),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=SPLIT_STEP_RETRY,
            )
        # Só agora em To Do: a factory pega a primeira e as outras esperam pelos bloqueadores.
        for sub in subs:
            await workflow.execute_activity(
                "move_issue",
                MoveIssueRequest(sub.issue_id, to_state=STATE_TODO, from_state=sub.state),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=SPLIT_STEP_RETRY,
                result_type=bool,
            )
        await self._comment(
            issue, split_done_comment(issue.identifier, subs, [part.title for part in parts])
        )
        return subs

    async def _resume(self, issue: PlanIssueInput, target: RepoTarget) -> PlanResult | None:
        """O que já existe no GitHub decide a etapa: PR aberta → In Review; PR mergeada → só
        comenta; plano commitado → In Progress. None: nada existe, planeja."""
        branch = BranchRequest(issue.identifier, target)
        pull: PullInfo | None = await workflow.execute_activity(
            "pull_request_info",
            branch,
            start_to_close_timeout=GITHUB_CHECK_TIMEOUT,
            retry_policy=GITHUB_CHECK_RETRY,
            result_type=PullInfo,
        )
        if pull is not None:
            return await self._resume_to(issue, STATE_IN_REVIEW)
        merged: str = await workflow.execute_activity(
            "merged_pull",
            branch,
            start_to_close_timeout=GITHUB_CHECK_TIMEOUT,
            retry_policy=GITHUB_CHECK_RETRY,
            result_type=str,
        )
        if merged:
            await self._comment(issue, delivered_comment(issue.identifier, merged))
            workflow.logger.info("%s já entregue (%s); não planeja", issue.identifier, merged)
            return PlanResult(identifier=issue.identifier, delivered=merged)
        has_plan: bool = await workflow.execute_activity(
            "plan_exists",
            branch,
            start_to_close_timeout=GITHUB_CHECK_TIMEOUT,
            retry_policy=GITHUB_CHECK_RETRY,
            result_type=bool,
        )
        if has_plan:
            return await self._resume_to(issue, STATE_IN_PROGRESS)
        return None

    async def _resume_to(self, issue: PlanIssueInput, to_state: str) -> PlanResult:
        # Só sai de To Do: a issue que recebeu a label em outro status fica onde está.
        if await workflow.execute_activity(
            "move_issue",
            MoveIssueRequest(issue.issue_id, to_state=to_state, from_state=STATE_TODO),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=bool,
        ):
            await self._comment(issue, resume_comment(issue.identifier, to_state))
        else:
            workflow.logger.info(
                "%s já planejada e fora de %s; não move", issue.identifier, STATE_TODO
            )
        return PlanResult(identifier=issue.identifier, resumed=to_state)

    async def _comment(self, issue: PlanIssueInput, body: str) -> None:
        await workflow.execute_activity(
            "post_comment",
            CommentRequest(issue.issue_id, str(workflow.uuid4()), body),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=str,
        )
