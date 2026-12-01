from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError
from temporalio.workflow import ActivityCancellationType

from software_factory.orchestration.cancellation import is_cancellation, raise_if_cancelled

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import (
        STATE_IN_PLANNING,
        STATE_IN_PROGRESS,
        STATE_TODO,
        AttachLinkRequest,
        Blocker,
        CloneRepoRequest,
        CommentRequest,
        CommitPlanRequest,
        MoveIssueRequest,
        PlanIssueInput,
        PlanRequest,
        PlanResult,
    )
    from software_factory.orchestration.dependencies import (
        blocked_comment_id,
        render_blocked_comment,
    )
    from software_factory.orchestration.repo_resolution import resolve_target
    from software_factory.orchestration.repos import pin_url
    from software_factory.orchestration.token_reporting import publish_token_usage

MOVE_ISSUE_TIMEOUT = timedelta(seconds=30)
MOVE_ISSUE_RETRY = RetryPolicy(maximum_attempts=5)


@workflow.defn
class PlanIssueWorkflow:
    """Primeiro confere os bloqueadores da issue: com algum aberto, comenta na issue (um comentário
    por issue, editado no lugar) e encerra sem mover nem criar sandbox; a reconciliação retoma
    quando o último bloqueador fecha. Sem bloqueio: move a issue para In Planning; um sandbox por issue: cria, clona, gera o plano, commita em
    factory/<issue> e sempre destrói; por fim move a issue para In Progress.

    Em falha a issue fica no status em que estava (sem compensação)."""

    @workflow.run
    async def run(self, issue: PlanIssueInput) -> PlanResult:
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
            return PlanResult(
                identifier=issue.identifier, blocked=tuple(b.identifier for b in blockers)
            )
        # Antes de mover: issue sem repo resolvido não sai de To Do.
        target = await resolve_target(issue)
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
        sandbox_id: str = await workflow.execute_activity(
            "create_sandbox",
            issue.issue_id,
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
        try:
            await workflow.execute_activity(
                "clone_repo",
                CloneRepoRequest(sandbox_id=sandbox_id, target=target),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
            plan: str = await workflow.execute_activity(
                "generate_plan",
                PlanRequest(sandbox_id=sandbox_id, issue=issue),
                start_to_close_timeout=timedelta(minutes=45),
                heartbeat_timeout=timedelta(minutes=2),
                retry_policy=RetryPolicy(maximum_attempts=2),
                result_type=str,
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
