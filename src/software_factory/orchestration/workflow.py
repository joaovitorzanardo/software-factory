from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, WorkflowAlreadyStartedError

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import (
        STATE_IN_PROGRESS,
        STATE_TODO,
        AttachLinkRequest,
        Blocker,
        ClaimRepoInput,
        ClaimResult,
        CloneRepoRequest,
        CommentRequest,
        CommitPlanRequest,
        MoveIssueRequest,
        PlanIssueInput,
        PlanRequest,
        PlanResult,
        RepoTarget,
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
    quando o último bloqueador fecha. Sem bloqueio: resolve o repo e pega a vez dele pelo
    `ClaimRepoWorkflow` (filho `claim-repo-<repo>`, uma issue por repo por vez). Repo ocupado por
    outra issue: comenta a fila na issue (um comentário por issue, editado no lugar) e encerra sem
    sandbox; a issue fica em To Do até o repo liberar. Repo livre: o claim move a issue para In
    Planning; um sandbox por issue: cria, clona, gera o plano, commita em factory/<issue> e sempre
    destrói; por fim move a issue para In Progress.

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
        # O claim checa os ocupantes do repo e, livre, move para In Planning (só sai de To Do:
        # issue que recebeu a label em outro status é planejada sem mover; In Progress é validado
        # já aqui para não descobrir no fim, com o plano já commitado).
        claim = await self._claim_repo(issue, target)
        if not claim.claimed:
            # Import tardio: repo_queue → dispatch → workflow (ciclo).
            with workflow.unsafe.imports_passed_through():
                from software_factory.orchestration.repo_queue import (
                    queued_comment_id,
                    render_queued_comment,
                )
            holders = list(claim.holders)
            await workflow.execute_activity(
                "upsert_comment",
                CommentRequest(
                    issue.issue_id,
                    queued_comment_id(issue.issue_id),
                    render_queued_comment(target.repo, holders, requeued=claim.requeued),
                ),
                start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
                retry_policy=MOVE_ISSUE_RETRY,
            )
            workflow.logger.info(
                "%s na fila de %s atrás de %s; planejamento não começa",
                issue.identifier,
                target.repo,
                ", ".join(h.identifier for h in holders),
            )
            return PlanResult(
                identifier=issue.identifier,
                queued_behind=tuple(h.identifier for h in holders),
            )
        if not claim.moved:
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
            branch: str = await workflow.execute_activity(
                "commit_plan",
                CommitPlanRequest(
                    sandbox_id=sandbox_id, identifier=issue.identifier, target=target
                ),
                start_to_close_timeout=timedelta(minutes=3),
                retry_policy=RetryPolicy(maximum_attempts=3),
                result_type=str,
            )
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
            workflow.logger.warning(
                "não fixou o repo de %s na issue: %s", issue.identifier, error
            )
        await publish_token_usage(issue.issue_id)
        await workflow.execute_activity(
            "move_issue",
            MoveIssueRequest(issue.issue_id, to_state=STATE_IN_PROGRESS),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=bool,
        )
        return PlanResult(
            identifier=issue.identifier, plan=plan, sandbox_id=sandbox_id, branch=branch
        )

    async def _claim_repo(self, issue: PlanIssueInput, target: RepoTarget) -> ClaimResult:
        """Roda o claim do repo como filho; se outra issue está reivindicando o mesmo repo agora
        (id do filho em uso), espera `CLAIM_RETRY_DELAY` e tenta de novo, até `CLAIM_ATTEMPTS`."""
        # Import tardio: queue_workflow → dispatch → workflow (ciclo).
        with workflow.unsafe.imports_passed_through():
            from software_factory.orchestration.queue_workflow import (
                CLAIM_ATTEMPTS,
                CLAIM_RETRY_DELAY,
                ClaimRepoWorkflow,
                claim_workflow_id,
            )
        for attempt in range(1, CLAIM_ATTEMPTS + 1):
            try:
                return await workflow.execute_child_workflow(
                    ClaimRepoWorkflow.run,
                    ClaimRepoInput(issue, target.repo),
                    id=claim_workflow_id(target.repo),
                )
            except WorkflowAlreadyStartedError:
                if attempt == CLAIM_ATTEMPTS:
                    break
                await workflow.sleep(CLAIM_RETRY_DELAY)
        raise ApplicationError(
            f"{issue.identifier}: claim de {target.repo} ocupado em {CLAIM_ATTEMPTS} tentativas",
            non_retryable=True,
        )
