import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, FailureError
from temporalio.workflow import ActivityCancellationType

from software_factory.orchestration.cancellation import is_cancellation, raise_if_cancelled

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.event_reporting import record_event, record_failure
    from software_factory.orchestration.issue_state import publish_outcome, publish_start
    from software_factory.orchestration.metadata_reporting import record_issue, record_pull
    from software_factory.orchestration.models import (
        OUTCOME_CANCELED,
        OUTCOME_FAILED,
        OUTCOME_MERGED,
        OUTCOME_NO_PR,
        OUTCOME_SKIPPED,
        OUTCOME_STOPPED,
        MERGE_METHOD_SQUASH,
        PR_MERGED,
        PR_OPEN,
        STATE_DONE,
        STATE_IN_REVIEW,
        BranchRequest,
        CommentRequest,
        CreateIssueRequest,
        EventKind,
        EventLevel,
        FollowUpIssue,
        HumanAnswer,
        MergeRequest,
        MergeResult,
        MoveIssueRequest,
        PlanIssueInput,
        PullInfo,
        PullRecord,
        QuestionReason,
        ReviewFinding,
        ReviewFixRequest,
        ReviewReport,
        ReviewRequest,
        ReviewResult,
        ReviewRound,
        SessionResult,
        TestRunResult,
        finding_key,
    )
    from software_factory.orchestration.repo_resolution import resolve_target
    from software_factory.orchestration.token_usage import STAGE_REVIEW
    from software_factory.orchestration.token_reporting import publish_token_usage
    from software_factory.orchestration.interruptions import SessionInterruption, execute_session
    from software_factory.orchestration.sessions import (
        SessionOutcome,
        SessionWorkflow,
        blocked_label,
        blocked_question,
        failure_message,
    )

# Rodadas seguidas sem merge antes de perguntar no Linear: correção da review, review que falhou,
# head vermelho antes da review e merge recusado por head_changed (alguém empurrou).
MAX_REVIEW_ROUNDS = 3
# Rótulo curto da pergunta de travamento nas clarificações (o comentário leva o texto inteiro).
REVIEW_STUCK_QUESTION = (
    "Fiz {n} rodadas de review e correção sem aprovação. Como devo seguir?"
)
# Título da issue de follow-up (o título do achado vem do LLM, sem limite).
FOLLOW_UP_TITLE_CAP = 200
# Resumo da rodada em que o head clonado estava vermelho e nem foi revisado.
RED_BEFORE_REVIEW = "testes vermelhos antes da review; corrigidos no loop de correção"
QUICK_CALL_TIMEOUT = timedelta(seconds=30)
QUICK_CALL_RETRY = RetryPolicy(maximum_attempts=5)
# mergeable=None (GitHub ainda calculando) vira erro retentável: espera entre tentativas.
MERGE_RETRY = RetryPolicy(initial_interval=timedelta(seconds=10), maximum_attempts=5)


def finding_where(f: ReviewFinding) -> str:
    return f"{f.file}:{f.line}" if f.line is not None else f.file


def previous_reviewed_sha(rounds: list[ReviewRound]) -> str:
    """Sha da última rodada que revisou de fato (rodadas sem review não têm); "" = nenhuma."""
    for r in reversed(rounds):
        if r.reviewed_sha:
            return r.reviewed_sha
    return ""


def format_review_summary(
    round: int,
    report: ReviewReport,
    follow_ups: dict[str, FollowUpIssue],
    confirm_sensitive_files: bool = True,
) -> str:
    lines = [f"**software-factory: review {round}**", "", report.summary, ""]
    if report.delta_base:
        lines.insert(-1, f"Escopo: só o delta desde `{report.delta_base[:12]}`.")
    if report.security_skipped:
        lines.insert(-1, "Lente de security pulada: o delta não toca superfície de risco.")
    if not report.findings:
        lines.append("- (sem achados)")
    for f in report.findings:
        line = (
            f"- [{f.lens}/{f.severity}] `{f.decision}` `{finding_where(f)}`: "
            f"{f.title} ({f.reason})"
        )
        follow_up = follow_ups.get(finding_key(f))
        if follow_up is not None:
            line += f" → [{follow_up.identifier}]({follow_up.url})"
        lines.append(line)
    if follow_ups:
        links = ", ".join(f"[{i.identifier}]({i.url})" for i in follow_ups.values())
        lines += ["", f"Issues de follow-up: {links}"]
    if report.sensitive_files:
        files = ", ".join(f"`{path}`" for path in report.sensitive_files)
        note = "" if confirm_sensitive_files else (
            " (merge sem confirmação: FACTORY_CONFIRM_SENSITIVE_FILES=false)"
        )
        lines += ["", f"Arquivos sensíveis no diff{note}: {files}"]
    return "\n".join(lines)


def follow_up_description(issue: PlanIssueInput, f: ReviewFinding) -> str:
    origin = f"[{issue.identifier}]({issue.url})" if issue.url else issue.identifier
    return (
        f"Achado da review automática da PR de {origin} "
        f"({f.lens}/{f.severity}), em `{finding_where(f)}`.\n\n"
        f"{f.detail}\n\n"
        f"**Por que virou issue:** {f.reason}\n\n"
        f"_Criada pela review automática de {issue.identifier}. "
        "Adicione a label Feature ou Bug para a software-factory assumir esta issue._"
    )


def asks_question(findings: list[ReviewFinding]) -> str:
    items = "\n\n".join(
        f"**{i}. {f.title}** (`{finding_where(f)}`, {f.lens}/{f.severity})\n\n{f.detail}"
        for i, f in enumerate(findings, start=1)
    )
    return f"A review da PR levantou {len(findings)} ponto(s) que precisam de decisão:\n\n{items}"


def sensitive_files_question(pull: PullInfo, sha: str, files: tuple[str, ...]) -> str:
    items = "\n".join(f"- `{path}`" for path in files)
    return (
        f"A review aprovou a PR {pull.url} (sha `{sha}`), mas ela muda arquivos sensíveis, que "
        "alteram o comportamento do agente, da CI ou dos testes:\n\n"
        f"{items}\n\n"
        "Confira essas mudanças e responda nesta thread para eu fazer o merge deste sha. "
        "O merge só acontece com a sua confirmação."
    )


def review_stuck_question(n: int, last_round: ReviewRound) -> str:
    items = "\n".join(
        f"- [{f.lens}/{f.severity}] `{f.decision}` `{finding_where(f)}`: {f.title}"
        for f in last_round.findings
    )
    notes = ""
    if last_round.fix_notes:
        notes = f"\n\n**Resumo da última correção:**\n{last_round.fix_notes}"
    return (
        f"Fiz {n} rodadas de review e correção e a PR ainda não foi aprovada.\n\n"
        f"**Última review ({last_round.number}):**\n{last_round.summary}\n\n"
        f"{items or '- (sem achados)'}{notes}\n\n"
        "Como devo seguir?"
    )


@workflow.defn
class ReviewIssueWorkflow(SessionWorkflow):
    """Issue em In Review: revisa a PR de factory/<issue> num sandbox (lentes correctness e
    security + triagem). A rodada 1 revisa a PR inteira; as seguintes só o delta desde o sha da
    última review (`important` novo vira follow-up; a security só roda se o delta tocar superfície
    de risco ou houver achado de security em aberto). Achados `issue` viram issues de follow-up
    no Linear, `ask` vira pergunta no Linear e `fix` vira uma sessão de correção (testes vermelhos depois dela entram
    no loop de correção). Repete até a review aprovar; então faz squash merge no sha revisado e
    move a issue para Done. Cada rodada começa com o merge da branch default em factory/<issue>
    (conflito: sessão de resolução). MAX_REVIEW_ROUNDS rodadas seguidas sem aprovação viram pergunta.
    Issue fora de In Review: para (OUTCOME_STOPPED), sem merge. Antes de cada sessão confere o
    orçamento da etapa (PER-49), como a implementação. Metadados (PER-26): grava projeto e issue
    depois de resolver o repo, a PR aberta (uma vez por run) e a PR mergeada com o sha.
    Em falha, sem compensação."""

    def __init__(self) -> None:
        super().__init__()
        # O histórico já tem push: nenhuma correção da review exige mudança.
        self._plan_sha = ""

    @workflow.signal
    def human_answer(self, answer: HumanAnswer) -> None:
        self._receive_answer(answer)

    @workflow.signal
    def stop_requested(self, outcome: str) -> None:
        self._receive_stop(outcome)

    @workflow.run
    async def run(self, issue: PlanIssueInput) -> ReviewResult:
        publish_start(issue.identifier, STAGE_REVIEW)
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
        publish_outcome(result.outcome)
        await self._record_outcome(issue, result)
        return result

    async def _record_outcome(self, issue: PlanIssueInput, result: ReviewResult) -> None:
        # Parada e merge viram evento; o EventStore fecha junto a pergunta aberta do workflow.
        if result.outcome == OUTCOME_STOPPED:
            await record_event(
                issue.issue_id,
                EventKind.STOPPED,
                EventLevel.INFO,
                f"A issue saiu de {STATE_IN_REVIEW}; a review parou.",
            )
        elif result.outcome == OUTCOME_MERGED:
            await record_event(
                issue.issue_id,
                EventKind.MERGED,
                EventLevel.INFO,
                f"Squash merge da PR {result.pr_url}",
            )

    async def _run(self, issue: PlanIssueInput) -> ReviewResult:
        still_in_review = await self._move(
            MoveIssueRequest(
                issue.issue_id,
                to_state=STATE_IN_REVIEW,
                from_state=STATE_IN_REVIEW,
                require_states=(STATE_DONE,),
            )
        )
        if not still_in_review:
            workflow.logger.info("%s saiu de %s; não revisa", issue.identifier, STATE_IN_REVIEW)
            return ReviewResult(issue.identifier, OUTCOME_SKIPPED)
        self._target = await resolve_target(issue)
        await record_issue(issue.issue_id, target=self.target, started=True)

        # A PR aberta é gravada uma vez por run (a primeira encontrada).
        pull_recorded = False
        rounds: list[ReviewRound] = []
        # Rodadas que não terminaram em merge (ver MAX_REVIEW_ROUNDS); a resposta à pergunta de
        # travamento zera.
        fix_rounds = 0
        follow_ups: list[str] = []
        # Follow-ups já criados, entre rodadas: a re-review que repete o achado reaproveita.
        known_follow_ups: dict[str, FollowUpIssue] = {}
        # Shas com arquivos sensíveis cujo merge a pessoa já confirmou: não pergunta de novo.
        confirmed_shas: list[str] = []
        while True:
            if not await self._still_in(issue, STATE_IN_REVIEW):
                return await self._stopped(issue, follow_ups)
            pull = await self._pull_info(issue)
            if pull is None:
                return await self._no_pr(issue, follow_ups)
            if not pull_recorded:
                await record_pull(PullRecord(issue.issue_id, pull.url, PR_OPEN))
                pull_recorded = True
            if fix_rounds >= MAX_REVIEW_ROUNDS:
                question = review_stuck_question(fix_rounds, rounds[-1])
                label = REVIEW_STUCK_QUESTION.format(n=fix_rounds)
                if not await self._ask(
                    issue, question, STATE_IN_REVIEW, reason=QuestionReason.FIX_LIMIT, label=label
                ):
                    return await self._stopped(issue, follow_ups)
                fix_rounds = 0
            # Antes de clonar: o sha revisado (e mergeado) já inclui a branch default.
            synced = await self._sync_branch(issue, STATE_IN_REVIEW)
            if synced is None:
                return await self._stopped(issue, follow_ups)
            if synced:
                # O merge mudou o head e o merge-base da PR.
                pull = await self._pull_info(issue)
                if pull is None:
                    return await self._no_pr(issue, follow_ups)

            number = len(rounds) + 1
            reviewed = await self._review_session(issue, pull, rounds)
            if reviewed is None:
                return await self._stopped(issue, follow_ups)
            if isinstance(reviewed, TestRunResult):
                # Head vermelho (checkpoint wip, push humano...): corrige antes de revisar; a
                # review e o merge só acontecem sobre um sha com os testes verdes.
                rounds.append(ReviewRound(number, RED_BEFORE_REVIEW))
                fix_rounds += 1
                green = await self._fix_until_green(
                    issue, SessionOutcome(reviewed), STATE_IN_REVIEW
                )
                if green is None:
                    return await self._stopped(issue, follow_ups)
                continue
            if isinstance(reviewed, str):
                # Sessão de review falhou: conta rodada (trava de custo) e revisa de novo.
                rounds.append(ReviewRound(number, f"review falhou: {reviewed}"))
                fix_rounds += 1
                continue
            report, reviewed_sha = reviewed
            review_round = ReviewRound(
                number, report.summary, report.findings, reviewed_sha=reviewed_sha
            )

            created = await self._create_follow_ups(issue, report, known_follow_ups)
            follow_ups += [
                i.identifier for i in created.values() if i.identifier not in follow_ups
            ]
            await workflow.execute_activity(
                "post_comment",
                CommentRequest(
                    issue.issue_id,
                    str(workflow.uuid4()),
                    format_review_summary(
                        number, report, created, self.target.confirm_sensitive_files
                    ),
                ),
                start_to_close_timeout=QUICK_CALL_TIMEOUT,
                retry_policy=QUICK_CALL_RETRY,
                result_type=str,
            )

            asks = [f for f in report.findings if f.decision == "ask"]
            fixes = [f for f in report.findings if f.decision == "fix"]
            if asks:
                label = f"Review {number}: " + "; ".join(f.title for f in asks)
                if not await self._ask(
                    issue,
                    asks_question(asks),
                    STATE_IN_REVIEW,
                    reason=QuestionReason.DECISION,
                    label=label,
                ):
                    return await self._stopped(issue, follow_ups)
                # Não corrige antes da resposta: a próxima review já a leva em conta.
                rounds.append(review_round)
                continue
            if fixes:
                outcome = await self._review_fix_session(issue, number, fixes)
                if outcome is None:
                    return await self._stopped(issue, follow_ups)
                if outcome.session is not None:
                    notes = outcome.session.summary
                else:
                    notes = outcome.tests.output
                rounds.append(
                    ReviewRound(
                        number,
                        report.summary,
                        report.findings,
                        fix_notes=notes,
                        reviewed_sha=reviewed_sha,
                    )
                )
                if outcome.blocked:
                    # Negativa ou correção sem mudança com vermelho: pergunta. A resposta leva a
                    # uma nova rodada, em que o achado `fix` vira uma sessão de correção só.
                    question = blocked_question(issue, outcome, STATE_IN_REVIEW)
                    label = blocked_label(outcome)
                    if not await self._ask(
                        issue, question, STATE_IN_REVIEW, reason=QuestionReason.BLOCKED, label=label
                    ):
                        return await self._stopped(issue, follow_ups)
                    fix_rounds = 0
                    continue
                if not outcome.tests.passed:
                    green = await self._fix_until_green(
                        issue, SessionOutcome(outcome.tests), STATE_IN_REVIEW
                    )
                    if green is None:
                        return await self._stopped(issue, follow_ups)
                fix_rounds += 1
                continue

            rounds.append(review_round)
            if (
                report.sensitive_files
                and self.target.confirm_sensitive_files
                and reviewed_sha not in confirmed_shas
            ):
                label = (
                    f"Confirmar o merge de {reviewed_sha[:12]} com "
                    f"{len(report.sensitive_files)} arquivo(s) sensível(is)"
                )
                question = sensitive_files_question(pull, reviewed_sha, report.sensitive_files)
                if not await self._ask(
                    issue,
                    question,
                    STATE_IN_REVIEW,
                    reason=QuestionReason.SENSITIVE_MERGE,
                    label=label,
                    files=report.sensitive_files,
                    sha=reviewed_sha,
                ):
                    return await self._stopped(issue, follow_ups)
                # A resposta confirma o merge deste sha; para parar, a pessoa move a issue.
                confirmed_shas.append(reviewed_sha)
            # Pedido de cancelamento durante a activity: qualquer desfecho (até falha) cancela.
            try:
                merge: MergeResult = await workflow.execute_activity(
                    "merge_pull_request",
                    MergeRequest(
                        issue.identifier, issue.title, pull.number, reviewed_sha, self.target
                    ),
                    start_to_close_timeout=QUICK_CALL_TIMEOUT,
                    retry_policy=MERGE_RETRY,
                    result_type=MergeResult,
                    # Cancelado no meio: o merge termina (ou não) antes de o workflow fechar.
                    cancellation_type=ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
                )
            finally:
                raise_if_cancelled()
            if merge.merged:
                await record_pull(
                    PullRecord(
                        issue.issue_id, pull.url, PR_MERGED, merge.sha, MERGE_METHOD_SQUASH
                    )
                )
                await self._move(
                    MoveIssueRequest(
                        issue.issue_id, to_state=STATE_DONE, from_state=STATE_IN_REVIEW
                    )
                )
                await publish_token_usage(issue.issue_id, final=True)
                return ReviewResult(
                    issue.identifier, OUTCOME_MERGED, pull.url, tuple(follow_ups)
                )
            if merge.head_changed:
                # Alguém empurrou depois da review: revisa o head novo. Conta rodada, para um
                # push contínuo não revisar sem fim.
                fix_rounds += 1
                continue
            question = (
                f"A PR {pull.url} não pode ser mergeada: {merge.reason}. "
                "Resolva no GitHub e responda nesta thread para eu revisar de novo e tentar o "
                "merge, ou diga como seguir."
            )
            label = f"Merge bloqueado: {merge.reason}"
            if not await self._ask(
                issue, question, STATE_IN_REVIEW, reason=QuestionReason.MERGE_BLOCKED, label=label
            ):
                return await self._stopped(issue, follow_ups)

    async def _pull_info(self, issue: PlanIssueInput) -> PullInfo | None:
        return await workflow.execute_activity(
            "pull_request_info",
            BranchRequest(issue.identifier, self.target),
            start_to_close_timeout=QUICK_CALL_TIMEOUT,
            retry_policy=QUICK_CALL_RETRY,
            result_type=PullInfo,
        )

    async def _no_pr(self, issue: PlanIssueInput, follow_ups: list[str]) -> ReviewResult:
        workflow.logger.info("%s sem PR aberta", issue.identifier)
        await publish_token_usage(issue.issue_id)
        return ReviewResult(issue.identifier, OUTCOME_NO_PR, follow_ups=tuple(follow_ups))

    async def _stopped(self, issue: PlanIssueInput, follow_ups: list[str]) -> ReviewResult:
        workflow.logger.info("%s saiu de %s; para a review", issue.identifier, STATE_IN_REVIEW)
        await publish_token_usage(issue.issue_id)
        return ReviewResult(issue.identifier, OUTCOME_STOPPED, follow_ups=tuple(follow_ups))

    async def _create_follow_ups(
        self, issue: PlanIssueInput, report: ReviewReport, known: dict[str, FollowUpIssue]
    ) -> dict[str, FollowUpIssue]:
        """Follow-ups dos achados `issue` da rodada. Cria só as chaves que não estão em `known`
        (que é atualizado); as já vistas reaproveitam a issue existente."""
        created: dict[str, FollowUpIssue] = {}
        for f in report.findings:
            key = finding_key(f)
            if f.decision != "issue" or key in created:
                continue
            if key in known:
                created[key] = known[key]
                continue
            created[key] = known[key] = await workflow.execute_activity(
                "create_issue",
                CreateIssueRequest(
                    origin_issue_id=issue.issue_id,
                    # Determinístico no replay: o retry da activity reaproveita a issue criada.
                    new_issue_id=str(workflow.uuid4()),
                    title=f"[{issue.identifier}] {f.title}"[:FOLLOW_UP_TITLE_CAP],
                    description=follow_up_description(issue, f),
                ),
                start_to_close_timeout=QUICK_CALL_TIMEOUT,
                retry_policy=QUICK_CALL_RETRY,
                result_type=FollowUpIssue,
            )
        return created

    async def _review_session(
        self, issue: PlanIssueInput, pull: PullInfo, rounds: list[ReviewRound]
    ) -> tuple[ReviewReport, str] | str | TestRunResult | None:
        """Roda os testes no head clonado e, se verde, faz a review da PR; devolve o relatório
        e o sha revisado, o TestRunResult vermelho (sem review) ou a mensagem de falha da sessão
        do Claude. Falhas de sandbox/clone/testes ainda falham o workflow. Testes ou review
        interrompidos (queda do worker, limite de uso da conta: espera o reset) repetem a sessão
        num sandbox novo, sem checkpoint (só leitura) e sem contar rodada. None = a issue saiu de
        In Review (parou)."""
        return await self._with_interruptions(
            issue,
            STATE_IN_REVIEW,
            "review",
            lambda: self._review_session_once(issue, pull, rounds),
        )

    async def _review_session_once(
        self, issue: PlanIssueInput, pull: PullInfo, rounds: list[ReviewRound]
    ) -> tuple[ReviewReport, str] | str | TestRunResult:
        sandbox_id = await self._create_sandbox(issue)
        try:
            reviewed_sha = await self._clone_branch(sandbox_id, issue)
            tests = await self._run_tests(sandbox_id)
            if not tests.passed:
                return tests
            try:
                report = await execute_session(
                    "review_pull",
                    ReviewRequest(
                        sandbox_id=sandbox_id,
                        issue=issue,
                        base_sha=pull.base_sha,
                        target=self.target,
                        history=tuple(rounds),
                        clarifications=tuple(self._clarifications),
                        previous_sha=previous_reviewed_sha(rounds),
                    ),
                    result_type=ReviewReport,
                    start_to_close_timeout=timedelta(minutes=30),
                )
            except ActivityError as error:
                return failure_message(error)
            return report, reviewed_sha
        finally:
            await self._kill_sandbox(sandbox_id)

    async def _review_fix_session(
        self, issue: PlanIssueInput, round: int, findings: list[ReviewFinding]
    ) -> SessionOutcome | None:
        """Corrige os achados `fix` da rodada, roda os testes e empurra o resultado. Falha da
        sessão do Claude vira vermelho (alimenta o loop) com checkpoint de melhor esforço.
        Correção ou testes interrompidos (queda do worker, limite de uso da conta: espera o
        reset) fazem checkpoint e repetem a sessão num sandbox novo, sem contar rodada. None = a
        issue saiu de In Review (parou)."""
        stage = f"correção da review {round}"
        return await self._with_interruptions(
            issue,
            STATE_IN_REVIEW,
            stage,
            lambda: self._review_fix_session_once(issue, round, findings, stage),
        )

    async def _review_fix_session_once(
        self, issue: PlanIssueInput, round: int, findings: list[ReviewFinding], stage: str
    ) -> SessionOutcome:
        sandbox_id = await self._create_sandbox(issue)
        try:
            base_sha = await self._clone_branch(sandbox_id, issue)
            try:
                session = await execute_session(
                    "implement_review_fix",
                    ReviewFixRequest(
                        sandbox_id=sandbox_id,
                        issue=issue,
                        round=round,
                        findings=tuple(findings),
                        target=self.target,
                        clarifications=tuple(self._clarifications),
                    ),
                    result_type=SessionResult,
                    start_to_close_timeout=timedelta(minutes=35),
                )
            except SessionInterruption:
                # Antes do kill_sandbox do finally: guarda o que a correção mudou.
                await self._checkpoint_interrupted(sandbox_id, issue, base_sha, stage)
                raise
            except ActivityError as error:
                message = f"implement_review_fix falhou: {failure_message(error)}"
                try:
                    await self._commit(
                        sandbox_id,
                        issue,
                        base_sha,
                        f"wip: review {round} de {issue.identifier} (correção falhou)",
                        require_changes=False,
                    )
                except ActivityError as commit_error:
                    workflow.logger.warning(
                        "%s: checkpoint da correção da review que falhou não foi empurrado: %s",
                        issue.identifier,
                        failure_message(commit_error),
                    )
                return SessionOutcome(TestRunResult(passed=False, output=message), stage)
            try:
                tests = await self._run_tests(sandbox_id)
            except SessionInterruption:
                # Antes do kill_sandbox do finally: guarda o que a correção mudou.
                await self._checkpoint_interrupted(sandbox_id, issue, base_sha, stage)
                raise
            if session.permission_denied:
                message = f"wip: review {round} de {issue.identifier} (edição negada)"
            elif tests.passed:
                message = f"fix: review {round} de {issue.identifier}"
            else:
                message = f"wip: review {round} de {issue.identifier} (testes vermelhos)"
            head = await self._commit(
                sandbox_id, issue, base_sha, message, require_changes=False
            )
            return SessionOutcome(tests, stage, session, changed=head != base_sha)
        finally:
            await self._kill_sandbox(sandbox_id)
