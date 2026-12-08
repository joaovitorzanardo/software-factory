import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeVar

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, FailureError
from temporalio.workflow import ActivityCancellationType

from software_factory.orchestration.cancellation import (  # noqa: F401 (reexportado)
    is_cancellation,
    raise_if_cancelled,
)

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import (
        OUTCOME_CANCELED,
        OUTCOME_FAILED,
        SYNC_CONFLICT,
        SYNC_MERGED,
        AnalyzeRequest,
        BranchRequest,
        Clarification,
        CloneBranchRequest,
        CommentRequest,
        CommitImplementationRequest,
        ConflictResolution,
        EventKind,
        EventLevel,
        FixAnalysis,
        FixAttempt,
        FixRequest,
        HumanAnswer,
        ImplementRequest,
        MoveIssueRequest,
        PlanIssueInput,
        ProviderAvailability,
        ProviderAvailabilityRequest,
        QuestionReason,
        RepoTarget,
        ResolveConflictsRequest,
        RunTestsRequest,
        SessionResult,
        StageSpend,
        StageSpendRequest,
        StopSessionRequest,
        SyncResult,
        TestRunResult,
        format_denials,
    )
    # Passa pelo sandbox: os testes trocam SESSION_HEARTBEAT_TIMEOUT e INTERRUPTION_POLICIES.
    from software_factory.orchestration.interruptions import (
        USAGE_LIMIT,
        InterruptionPolicy,
        LimitStep,
        SessionInterruption,
        classify,
        execute_session,
        usable_reset_epoch,
        usage_limit_notice,
        usage_limit_step,
    )
    from software_factory.providers.base import parse_usage_limit
    from software_factory.orchestration.budget import budget_label, budget_question, over_budget
    from software_factory.orchestration.token_usage import stage_for_workflow
    from software_factory.orchestration.event_reporting import record_event, record_failure
    from software_factory.orchestration.issue_state import (
        ACTIVITY_INTERRUPTION_WAIT,
        publish_activity,
        publish_answered,
        publish_attempt,
        publish_outcome,
        publish_start,
        publish_waiting,
    )

T = TypeVar("T")

# Movimento e checagem de status no Linear (reexportados por `workflow.py`).
MOVE_ISSUE_TIMEOUT = timedelta(seconds=30)
MOVE_ISSUE_RETRY = RetryPolicy(maximum_attempts=5)
# Correções seguidas sem verde antes de perguntar no Linear como seguir (trava de custo).
MAX_FIX_ATTEMPTS = 5
# Só as últimas tentativas vão para o prompt da análise.
ATTEMPTS_IN_PROMPT = 3
HUMAN_ANSWER_TIMEOUT = timedelta(days=7)
# Durante a espera, confere a cada fatia se a issue segue no status da sessão.
ANSWER_POLL_INTERVAL = timedelta(hours=1)
# Checagem de status no loop e na espera: tentativas ilimitadas, para uma instabilidade do
# Linear não derrubar dias de espera. ApplicationError não retentável ainda falha o workflow.
STATUS_CHECK_RETRY = RetryPolicy(maximum_interval=timedelta(minutes=5))
# Leitura do gasto da execução (orçamento, PER-49): melhor esforço, falha não derruba a sessão.
STAGE_SPEND_TIMEOUT = timedelta(seconds=30)
STAGE_SPEND_RETRY = RetryPolicy(maximum_attempts=3)
ANALYSIS_CAP = 3000
# Rótulo curto da pergunta de travamento nas clarificações (o comentário leva o texto inteiro).
STUCK_QUESTION = (
    "Fiz {n} tentativas de correção e os testes continuam vermelhos. Como devo seguir?"
)
# Rótulo da pergunta de estagnação (PER-49): duas correções seguidas com a mesma falha.
STAGNATION_QUESTION = (
    "As tentativas {a} e {b} de correção terminaram com a mesma falha. Como devo seguir?"
)


@dataclass(frozen=True)
class SessionOutcome:
    """Sessão que escreve código (implementação ou correção), já testada e empurrada."""

    tests: TestRunResult
    # Etapa para as mensagens ("implementação", "correção (tentativa 2)"...).
    stage: str = ""
    # None: sem resultado do Claude (sessão que falhou ou testes rodados sem sessão).
    session: SessionResult | None = None
    # HEAD empurrado != commit clonado.
    changed: bool = True
    attempt: int = 0
    # Plano de correção da sessão; None = implementação do plano original.
    fix: FixAnalysis | None = None

    @property
    def blocked(self) -> bool:
        """Negativa de permissão (mesmo com testes verdes) ou testes vermelhos sem nenhuma
        mudança: repetir a mesma sessão não adianta, pergunta no Linear."""
        if self.session is None:
            return False
        return self.session.permission_denied or (not self.tests.passed and not self.changed)


def blocked_label(outcome: SessionOutcome) -> str:
    """Rótulo curto nas clarificações (o comentário leva o texto inteiro)."""
    if outcome.session is not None and outcome.session.denied:
        return f"Sessão de {outcome.stage} bloqueada: {format_denials(outcome.session.denied)}"
    return f"Sessão de {outcome.stage} sem mudanças com os testes vermelhos"


def blocked_question(issue: PlanIssueInput, outcome: SessionOutcome, state: str) -> str:
    session = outcome.session
    denied = session.denied if session is not None else ()
    if denied:
        text = (
            f"A sessão de {outcome.stage} parou num bloqueio: o Claude Code negou "
            f"{format_denials(denied)}, e a mudança não foi feita."
        )
    else:
        text = (
            f"A sessão de {outcome.stage} não mudou nenhum arquivo e os testes continuam "
            "vermelhos; repetir a mesma sessão não adianta."
        )
    if session is not None and session.summary:
        text += f"\n\n**Resumo da sessão:**\n{session.summary}"
    if not outcome.tests.passed:
        text += f"\n\n**Saída dos testes:**\n```\n{outcome.tests.output[-2000:]}\n```"
    if outcome.changed:
        text += (
            "\n\nO que a sessão conseguiu mudar ficou num checkpoint em "
            f"`factory/{issue.identifier}`."
        )
    return text + (
        "\n\n**Para destravar:** mude o que for preciso no repo ou na issue e responda nesta "
        "thread; eu rodo **uma** nova sessão com a sua resposta (se ela parar no mesmo ponto, "
        f"pergunto de novo). Ou mova a issue para fora de {state} e de volta para recomeçar com "
        "a configuração atual do worker."
    )


def fix_attempt(number: int, fix: FixAnalysis, outcome: SessionOutcome) -> FixAttempt:
    session = outcome.session
    return FixAttempt(
        number,
        fix.analysis[:ANALYSIS_CAP],
        outcome.tests.output,
        summary=session.summary if session is not None else "",
        denied=session.denied if session is not None else (),
        changed=outcome.changed,
        signature=outcome.tests.signature,
    )


def stagnant(attempts: list[FixAttempt]) -> bool:
    """As duas últimas correções terminaram com a mesma assinatura (não vazia) de falha."""
    return (
        len(attempts) >= 2
        and attempts[-1].signature != ""
        and attempts[-1].signature == attempts[-2].signature
    )


def failure_message(error: ActivityError) -> str:
    """Mensagem da causa (ApplicationError, timeout...) de uma activity que falhou.
    Cancelamento não vira tentativa: propaga."""
    if is_cancellation(error):
        raise error
    return str(error.cause or error)[:2000]


def format_question(question: str, state: str) -> str:
    return (
        "**software-factory precisa de uma decisão** para seguir.\n"
        "\n"
        f"{question}\n"
        "\n"
        "_Responda **nesta thread** (reply a este comentário) para o workflow continuar. "
        f"Para parar, mova a issue para fora de {state}._"
    )


def stuck_question(n: int, last: FixAttempt, output: str) -> str:
    return (
        f"Fiz {n} tentativas de correção e os testes continuam vermelhos.\n\n"
        f"**Última análise:**\n{last.analysis[:ANALYSIS_CAP]}\n\n"
        + (f"**Resumo da última correção:**\n{last.summary}\n\n" if last.summary else "")
        + f"**Saída dos testes:**\n```\n{output[-2000:]}\n```\n\n"
        "Como devo seguir?"
    )


def stagnation_question(last: FixAttempt, tests: TestRunResult) -> str:
    names = ", ".join(f"`{name}`" for name in tests.failed_tests)
    which = f" (testes {names})" if names else ""
    return (
        f"As tentativas {last.number - 1} e {last.number} de correção terminaram com a mesma "
        f"falha{which}; repetir a correção não está adiantando.\n\n"
        f"**Última análise:**\n{last.analysis[:ANALYSIS_CAP]}\n\n"
        + (f"**Resumo da última correção:**\n{last.summary}\n\n" if last.summary else "")
        + f"**Saída dos testes:**\n```\n{tests.output[-2000:]}\n```\n\n"
        "Como devo seguir?"
    )


def interruption_question(stage: str, policy: InterruptionPolicy, n: int, state: str) -> str:
    return (
        f"A sessão de {stage} foi interrompida {n} vezes seguidas porque {policy.label}.\n\n"
        "O trabalho de cada interrupção ficou em checkpoints `wip` na branch da issue quando o "
        "sandbox ainda existia.\n\n"
        f"Responda nesta thread para eu repetir a sessão, ou mova a issue para fora de {state} "
        "para parar."
    )


def conflict_question(issue: PlanIssueInput, base: str, problem: str) -> str:
    branch = f"factory/{issue.identifier}"
    return (
        f"Não consegui atualizar `{branch}` com a branch default (`{base}`): {problem}\n\n"
        f"**Para destravar:** resolva o conflito em `{branch}` (merge de `{base}`, sem force "
        "push) e responda nesta thread, ou responda com orientações para eu tentar de novo."
    )


class SessionWorkflow:
    """Base das workflows que rodam sessões do Claude num sandbox por sessão, perguntam ao humano
    no Linear e corrigem testes vermelhos. Não é uma workflow (sem @workflow.defn): as subclasses
    declaram os signals `human_answer` e `stop_requested` e delegam a `_receive_answer` e
    `_receive_stop`."""

    def __init__(self) -> None:
        self._plan_sha: str | None = None
        self._clarifications: list[Clarification] = []
        self._pending_question: str | None = None
        self._answer: str | None = None
        # Preenchido pelo `run` da subclasse (resolve_target) antes de qualquer sessão.
        self._target: RepoTarget | None = None
        # Blocos de orçamento liberados (PER-49): cada resposta à pergunta de orçamento soma um.
        self._budget_blocks = 1
        # Outcome pedido pelo signal `stop_requested` (paused/canceled) antes do cancelamento.
        self._stop_outcome: str | None = None

    @property
    def target(self) -> RepoTarget:
        if self._target is None:
            raise ApplicationError("repo alvo não resolvido", non_retryable=True)
        return self._target

    def _receive_answer(self, answer: HumanAnswer) -> None:
        # Só vale reply à pergunta pendente, e só o primeiro.
        if answer.question_id == self._pending_question and self._answer is None:
            self._answer = answer.body

    def _receive_stop(self, outcome: str) -> None:
        self._stop_outcome = outcome

    async def _run_tracked(
        self, issue: PlanIssueInput, stage: str, outcome_of: Callable[[T], str]
    ) -> T:
        """Roda `self._run(issue)` publicando etapa e outcome nos search attributes (PER-27).

        Cancelamento publica o motivo do signal `stop_requested` (paused/canceled), ou
        `canceled` sem signal; outra falha publica `failed` e grava o evento `failure`. Em
        sucesso publica `outcome_of(result)`; o `_record_outcome` fica com a subclasse."""
        publish_start(issue.identifier, stage)
        try:
            result = await self._run(issue)  # type: ignore[attr-defined]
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
        publish_outcome(outcome_of(result))
        return result

    async def _move(self, request: MoveIssueRequest) -> bool:
        return await workflow.execute_activity(
            "move_issue",
            request,
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=MOVE_ISSUE_RETRY,
            result_type=bool,
        )

    async def _still_in(self, issue: PlanIssueInput, state: str) -> bool:
        return await workflow.execute_activity(
            "move_issue",
            MoveIssueRequest(issue.issue_id, to_state=state, from_state=state),
            start_to_close_timeout=MOVE_ISSUE_TIMEOUT,
            retry_policy=STATUS_CHECK_RETRY,
            result_type=bool,
        )

    async def _create_sandbox(self, issue: PlanIssueInput) -> str:
        """Cria o sandbox da sessão. Sem nenhum provedor elegível com crédito (limite gravado por
        outra sessão), vira `SessionInterruption(USAGE_LIMIT)`: o `_with_interruptions` pausa."""
        try:
            return await workflow.execute_activity(
                "create_sandbox",
                issue.issue_id,
                start_to_close_timeout=timedelta(minutes=3),
                retry_policy=RetryPolicy(maximum_attempts=3),
                result_type=str,
            )
        except ActivityError as error:
            if classify(error, (USAGE_LIMIT,)) is None:
                raise
            raise SessionInterruption(USAGE_LIMIT, error) from error

    @staticmethod
    def _limit_request(error: ActivityError) -> ProviderAvailabilityRequest:
        """O limite descrito nos `details` do erro (vazio/malformado vira None/`unknown`)."""
        cause = error.cause
        info = parse_usage_limit(cause) if isinstance(cause, ApplicationError) else None
        return ProviderAvailabilityRequest(
            failed_provider=info.provider if info else None,
            failed_reason=str(info.reason) if info else "unknown",
            failed_resets_at=info.resets_at if info else None,
        )

    async def _provider_availability(
        self, request: ProviderAvailabilityRequest
    ) -> ProviderAvailability:
        """Qual provedor está elegível depois do limite em `request` (lê limites e config)."""
        return await workflow.execute_activity(
            "provider_availability",
            request,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=STATUS_CHECK_RETRY,
            result_type=ProviderAvailability,
        )

    async def _clone_branch(
        self, sandbox_id: str, issue: PlanIssueInput, full_history: bool = False
    ) -> str:
        return await workflow.execute_activity(
            "clone_branch",
            CloneBranchRequest(
                sandbox_id=sandbox_id,
                identifier=issue.identifier,
                target=self.target,
                full_history=full_history,
            ),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=RetryPolicy(maximum_attempts=3),
            result_type=str,
        )

    async def _run_tests(self, sandbox_id: str, round: int | None = None) -> TestRunResult:
        # Uma tentativa só: timeout já vira vermelho dentro da activity. Queda do worker vira
        # SessionInterruption (o chamador faz o checkpoint e repete a sessão).
        return await execute_session(
            "run_tests",
            RunTestsRequest(sandbox_id=sandbox_id, target=self.target, round=round),
            result_type=TestRunResult,
            start_to_close_timeout=timedelta(minutes=12),
        )

    async def _kill_sandbox(self, sandbox_id: str) -> None:
        await workflow.execute_activity(
            "kill_sandbox",
            sandbox_id,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

    async def _commit(
        self,
        sandbox_id: str,
        issue: PlanIssueInput,
        base_sha: str,
        message: str,
        require_changes: bool,
    ) -> str:
        """Commit + push; devolve o HEAD empurrado (igual a `base_sha` = nada mudou)."""
        # Pedido de cancelamento durante a activity: qualquer desfecho (até falha) cancela.
        try:
            head: str = await workflow.execute_activity(
                "commit_implementation",
                CommitImplementationRequest(
                    sandbox_id=sandbox_id,
                    identifier=issue.identifier,
                    base_sha=base_sha,
                    target=self.target,
                    message=message,
                    require_changes=require_changes,
                ),
                start_to_close_timeout=timedelta(minutes=3),
                retry_policy=RetryPolicy(maximum_attempts=3),
                result_type=str,
                # Cancelado no meio do push: espera o push terminar antes de o workflow fechar.
                cancellation_type=ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
            )
        finally:
            raise_if_cancelled()
        return head

    async def _sync_branch(self, issue: PlanIssueInput, state: str) -> bool | None:
        """Merge da branch default em factory/<ID> (no GitHub). Conflito vira uma sessão de
        resolução; se ela não resolve, pergunta no Linear e a resposta tenta de novo.
        Devolve True se a branch mudou, False se já estava atualizada e None se a issue saiu de
        `state` durante a pergunta ou a espera do limite de uso (parou)."""
        changed = False
        # Uma resolução empurrada e o GitHub ainda vê conflito (a default andou de novo, ou o
        # merge não chegou ao remoto): pergunta, em vez de abrir sandboxes sem fim.
        resolved_before = False
        while True:
            # Pedido de cancelamento durante a activity: qualquer desfecho (até falha) cancela.
            try:
                sync: SyncResult = await workflow.execute_activity(
                    "sync_branch",
                    BranchRequest(issue.identifier, self.target),
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=5),
                    result_type=SyncResult,
                    # Cancelado no meio do merge: espera o merge terminar antes de fechar.
                    cancellation_type=ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
                )
            finally:
                raise_if_cancelled()
            if sync.status == SYNC_MERGED:
                changed = True
            if sync.status != SYNC_CONFLICT:
                return changed
            if resolved_before:
                problem = "o conflito continuou depois de uma resolução já empurrada."
            else:
                found = await self._conflict_session(issue, sync.base_branch, state)
                if found is None:
                    return None
                problem = found
            if not problem:
                changed = resolved_before = True
                continue
            resolved_before = False
            question = conflict_question(issue, sync.base_branch, problem)
            label = f"Conflito de merge de {sync.base_branch} em factory/{issue.identifier}"
            if not await self._ask(
                issue, question, state, reason=QuestionReason.MERGE_CONFLICT, label=label
            ):
                return None

    async def _conflict_session(
        self, issue: PlanIssueInput, base: str, state: str | None
    ) -> str | None:
        """Resolve o conflito do merge de `base` em factory/<ID> num sandbox próprio e empurra o
        commit do merge. Devolve "" se resolveu, ou o motivo de não ter resolvido. Falhas de
        sandbox, clone e commit ainda falham o workflow. Sessão interrompida (queda do worker,
        limite de uso: espera o reset) repete num sandbox novo, sem checkpoint (o merge pela
        metade não vai para a branch). None = a issue saiu de `state` (parou)."""
        return await self._with_interruptions(
            issue,
            state,
            "resolução de conflito",
            lambda: self._conflict_session_once(issue, base),
        )

    async def _conflict_session_once(self, issue: PlanIssueInput, base: str) -> str:
        sandbox_id = await self._create_sandbox(issue)
        try:
            base_sha = await self._clone_branch(sandbox_id, issue, full_history=True)
            try:
                resolution = await execute_session(
                    "resolve_conflicts",
                    ResolveConflictsRequest(
                        sandbox_id=sandbox_id,
                        issue=issue,
                        target=self.target,
                        base_branch=base,
                        clarifications=tuple(self._clarifications),
                    ),
                    result_type=ConflictResolution,
                    start_to_close_timeout=timedelta(minutes=35),
                )
            except ActivityError as error:
                return f"a sessão de resolução de conflito falhou ({failure_message(error)})."
            if resolution.unresolved:
                files = ", ".join(f"`{path}`" for path in resolution.unresolved)
                problem = f"a sessão de resolução deixou conflitos sem resolver em {files}."
                if resolution.session is not None and resolution.session.summary:
                    problem += f"\n\n**Resumo da sessão:**\n{resolution.session.summary}"
                return problem
            await self._commit(
                sandbox_id,
                issue,
                base_sha,
                f"merge: {base} em factory/{issue.identifier}",
                require_changes=False,
            )
            return ""
        finally:
            await self._kill_sandbox(sandbox_id)

    async def _with_interruptions(
        self,
        issue: PlanIssueInput,
        state: str | None,
        stage: str,
        body: Callable[[], Awaitable[T]],
    ) -> T | None:
        """Roda `body` (uma sessão inteira, com sandbox próprio) e o repete quando a sessão é
        interrompida (`SessionInterruption`): o corpo já fez o checkpoint. Interrupção não conta
        tentativa nem rodada.

        Por interrupção: conta no contador da política; na `policy.limit`-ésima seguida, pergunta
        no Linear em vez de esperar (sem `state`, falha o workflow) e a resposta zera o contador.
        Senão avisa no Linear se a política pedir e espera o que ela mandar, conferindo a cada
        `ANSWER_POLL_INTERVAL` se a issue segue em `state`.

        Limite de uso (`consults_providers`, PER-41): consulta `provider_availability`. Com
        provedor elegível, repete já (failover), sem aviso e sem contar. Sem nenhum, espera o
        menor reset (conta no teto) ou, se algum bloqueado não informou reset, espera em
        intervalos de `CREDIT_RETRY_INTERVAL` sem teto e com um aviso só por pausa.

        Orçamento (PER-49): antes de cada execução de `body`, inclusive as repetições, confere o
        gasto da execução do workflow e pergunta no Linear se passou do limite (`_check_budget`).
        None = a issue saiu de `state` durante a pergunta ou a espera (parou)."""
        counts: dict[str, int] = {}
        credit_paused = False
        # Provedor do qual o último failover fugiu: se a sessão seguinte bate o limite de novo
        # nele, o limite não chegou ao banco (gravação falhou) e repetir seria um loop sem espera.
        failed_over_from: str | None = None
        while True:
            if not await self._check_budget(issue, state):
                workflow.logger.info(
                    "%s saiu de %s durante a pergunta de orçamento; para", issue.identifier, state
                )
                return None
            try:
                return await body()
            except SessionInterruption as interruption:
                policy = interruption.policy
                workflow.logger.warning(
                    "%s: sessão de %s interrompida (%s)", issue.identifier, stage, policy.name
                )
                now = workflow.now()
                if policy.consults_providers:
                    request = self._limit_request(interruption.error)
                    availability = await self._provider_availability(request)
                    now = workflow.now()
                    if (
                        failed_over_from is not None
                        and request.failed_provider == failed_over_from
                    ):
                        workflow.logger.warning(
                            "%s: limite de %s de novo depois do failover; espera o reset dele",
                            issue.identifier,
                            failed_over_from,
                        )
                        reset = usable_reset_epoch(interruption.error, now)
                        availability = ProviderAvailability(
                            None, None, reset, reset is None, (failed_over_from,)
                        )
                    failed_over_from = None
                    step = usage_limit_step(availability, now)
                    if step.failover_to is not None:
                        failed_over_from = request.failed_provider
                        workflow.logger.info(
                            "%s: failover from %s para %s na sessão de %s",
                            issue.identifier,
                            availability.failover_from,
                            step.failover_to,
                            stage,
                        )
                        continue
                    if step.capped:
                        credit_paused = False
                        asked = await self._count_interruption(
                            issue, state, stage, policy, counts, interruption
                        )
                        if asked is None:
                            return None
                        if asked:
                            continue
                        await self._post_pause_notice(issue, state, interruption, stage, now, step, availability)
                    elif not credit_paused:
                        credit_paused = True
                        await self._post_pause_notice(issue, state, interruption, stage, now, step, availability)
                    wait = step.wait
                else:
                    asked = await self._count_interruption(
                        issue, state, stage, policy, counts, interruption
                    )
                    if asked is None:
                        return None
                    if asked:
                        continue
                    wait = policy.wait(interruption.error, now)
                    if policy.notice is not None:
                        text = policy.notice(interruption.error, now + wait, stage, now)
                        await self._post_notice(issue, state, text)
                if not await self._sleep_in_state(issue, state, wait):
                    workflow.logger.info(
                        "%s saiu de %s durante a espera; para", issue.identifier, state
                    )
                    return None

    async def _check_budget(self, issue: PlanIssueInput, state: str | None) -> bool:
        """Orçamento da etapa (PER-49): lê o gasto desta execução e, se passou de
        `limite × blocos`, pergunta no Linear; cada resposta libera mais um bloco e confere de
        novo (uma sessão pode ter estourado mais de um). Falha ao ler o gasto só gera warning.
        False = a issue saiu de `state` durante a pergunta (parar)."""
        if state is None or self._target is None:
            return True
        info = workflow.info()
        found = stage_for_workflow(info.workflow_id)
        budget = self._target.budget
        if found is None or not budget.enabled_for(found[0]):
            return True
        stage = found[0]
        while True:
            try:
                spend: StageSpend = await workflow.execute_activity(
                    "stage_spend",
                    StageSpendRequest(info.workflow_id, info.run_id),
                    start_to_close_timeout=STAGE_SPEND_TIMEOUT,
                    retry_policy=STAGE_SPEND_RETRY,
                    result_type=StageSpend,
                )
            except ActivityError as error:
                if is_cancellation(error):
                    raise
                workflow.logger.warning(
                    "%s: não li o orçamento da etapa (%s); segue sem a trava",
                    issue.identifier,
                    error.cause or error,
                )
                return True
            if not over_budget(spend, budget, stage, self._budget_blocks):
                return True
            question = budget_question(spend, budget, stage, self._budget_blocks, state)
            label = budget_label(spend, budget, stage)
            if not await self._ask(
                issue, question, state, reason=QuestionReason.BUDGET, label=label
            ):
                return False
            self._budget_blocks += 1

    async def _count_interruption(
        self,
        issue: PlanIssueInput,
        state: str | None,
        stage: str,
        policy: InterruptionPolicy,
        counts: dict[str, int],
        interruption: SessionInterruption,
    ) -> bool | None:
        """Conta a interrupção; na `policy.limit`-ésima seguida pergunta no Linear (sem `state`,
        falha o workflow). True = perguntou e a resposta zerou o contador (repetir já); False =
        abaixo do teto; None = a issue saiu de `state` durante a pergunta."""
        counts[policy.counter] = counts.get(policy.counter, 0) + 1
        n = counts[policy.counter]
        if n < policy.limit:
            return False
        if state is None:
            raise ApplicationError(
                f"{issue.identifier}: sessão de {stage} interrompida {n} vezes"
                f" seguidas ({policy.label})",
                non_retryable=True,
            ) from interruption
        question = interruption_question(stage, policy, n, state)
        label = f"Sessão de {stage} interrompida {n} vezes seguidas"
        if not await self._ask(
            issue, question, state, reason=QuestionReason.INTERRUPTED, label=label
        ):
            return None
        counts[policy.counter] = 0
        return True

    async def _post_pause_notice(
        self,
        issue: PlanIssueInput,
        state: str | None,
        interruption: SessionInterruption,
        stage: str,
        now: datetime,
        step: LimitStep,
        availability: ProviderAvailability,
    ) -> None:
        text = usage_limit_notice(
            interruption.error,
            now + step.wait,
            stage,
            now,
            known_reset=step.known_reset,
            blocked=availability.blocked,
        )
        await self._post_notice(issue, state, text)

    async def _post_notice(self, issue: PlanIssueInput, state: str | None, text: str) -> None:
        if state is not None:
            text += f"\n\n_Para parar, mova a issue para fora de {state}._"
        await workflow.execute_activity(
            "post_comment",
            CommentRequest(issue.issue_id, str(workflow.uuid4()), text),
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
            result_type=str,
        )

    async def _sleep_in_state(
        self, issue: PlanIssueInput, state: str | None, wait: timedelta
    ) -> bool:
        """Dorme `wait` em fatias de no máximo `ANSWER_POLL_INTERVAL`, conferindo depois de cada
        fatia (também a última, antes do sandbox novo) se a issue segue em `state`. False = saiu
        (parar). Sem `state`, um timer só; espera zero não cria timer. Durante a espera,
        FactoryActivity fica em `interruption_wait`."""
        if wait <= timedelta(0):
            return True
        publish_activity(ACTIVITY_INTERRUPTION_WAIT)
        if state is None:
            await workflow.sleep(wait)
            return True
        deadline = workflow.now() + wait
        while True:
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                return True
            await workflow.sleep(min(ANSWER_POLL_INTERVAL, remaining))
            if not await self._still_in(issue, state):
                return False

    async def _checkpoint_interrupted(
        self, sandbox_id: str, issue: PlanIssueInput, base_sha: str, stage: str
    ) -> None:
        """Checkpoint de melhor esforço de uma sessão interrompida: encerra a IA e empurra o
        que ela mudou como `wip`. Sandbox morto (expirado) pula o commit; nenhuma falha aqui
        falha o workflow, mas cancelamento propaga."""
        try:
            await workflow.execute_activity(
                "stop_session",
                StopSessionRequest(sandbox_id),
                start_to_close_timeout=timedelta(seconds=90),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )
        except ActivityError as error:
            workflow.logger.warning(
                "%s: sessão interrompida sem checkpoint (sandbox inacessível): %s",
                issue.identifier,
                failure_message(error),
            )
            return
        try:
            await self._commit(
                sandbox_id,
                issue,
                base_sha,
                f"wip: {stage} de {issue.identifier} (sessão interrompida)",
                require_changes=False,
            )
        except ActivityError as error:
            workflow.logger.warning(
                "%s: checkpoint da sessão interrompida não foi empurrado: %s",
                issue.identifier,
                failure_message(error),
            )

    async def _implement_session(
        self, issue: PlanIssueInput, state: str, attempt: int, fix: FixAnalysis | None = None
    ) -> SessionOutcome | None:
        """Implementa o plano (attempt 0) ou a correção, roda os testes e empurra o resultado:
        commit final se verde, checkpoint `wip` se vermelho ou com negativa. Falha da sessão de
        correção vira resultado vermelho (alimenta o loop); a da implementação inicial falha o
        workflow. Sessão interrompida (queda ou parada do worker, limite de uso da conta) faz
        checkpoint e repete num sandbox novo, sem contar tentativa; no limite de uso, espera o
        reset antes. None = a issue saiu de `state` (parou)."""
        stage = "implementação" if fix is None else f"correção (tentativa {attempt})"
        return await self._with_interruptions(
            issue, state, stage, lambda: self._implement_session_once(issue, attempt, fix)
        )

    async def _implement_session_once(
        self, issue: PlanIssueInput, attempt: int, fix: FixAnalysis | None
    ) -> SessionOutcome:
        sandbox_id = await self._create_sandbox(issue)
        try:
            base_sha = await self._clone_branch(sandbox_id, issue)
            if self._plan_sha is None:
                self._plan_sha = base_sha
            stage = "implementação" if fix is None else f"correção (tentativa {attempt})"
            try:
                session_or_failure = await self._session_and_tests(sandbox_id, issue, attempt, fix)
            except SessionInterruption:
                # Antes do kill_sandbox do finally: guarda o que a sessão mudou.
                await self._checkpoint_interrupted(sandbox_id, issue, base_sha, stage)
                raise
            if isinstance(session_or_failure, TestRunResult):
                failed = session_or_failure
                # Melhor esforço: guarda o que a sessão chegou a mudar; sem isso, segue.
                try:
                    await self._commit(
                        sandbox_id,
                        issue,
                        base_sha,
                        f"wip: tentativa {attempt} de {issue.identifier} (correção falhou)",
                        require_changes=False,
                    )
                except ActivityError as commit_error:
                    workflow.logger.warning(
                        "%s: checkpoint da correção que falhou não foi empurrado: %s",
                        issue.identifier,
                        failure_message(commit_error),
                    )
                return SessionOutcome(failed, stage, attempt=attempt, fix=fix)
            session, tests = session_or_failure
            if session.permission_denied:
                # Sem PR com trabalho bloqueado: o parcial vira checkpoint e a pessoa decide.
                message = f"wip: tentativa {attempt} de {issue.identifier} (edição negada)"
            elif tests.passed:
                message = f"feat: implementa {issue.identifier}"
            else:
                message = f"wip: tentativa {attempt} de {issue.identifier} (testes vermelhos)"
            head = await self._commit(
                sandbox_id,
                issue,
                base_sha,
                message,
                # Exige mudança só no verde direto sobre o plano e sem negativa: depois de um
                # checkpoint, uma correção sem mudança ainda vale; com negativa, pergunta.
                require_changes=(
                    tests.passed and base_sha == self._plan_sha and not session.permission_denied
                ),
            )
            return SessionOutcome(tests, stage, session, head != base_sha, attempt, fix)
        finally:
            await self._kill_sandbox(sandbox_id)

    async def _session_and_tests(
        self, sandbox_id: str, issue: PlanIssueInput, attempt: int, fix: FixAnalysis | None
    ) -> tuple[SessionResult, TestRunResult] | TestRunResult:
        """Sessão de implementação ou correção seguida dos testes. Falha da correção devolve o
        resultado vermelho (sem testes); interrupção levanta `SessionInterruption`."""
        # Uma tentativa só: um retry não caberia na vida do sandbox (~55 min).
        if fix is None:
            session = await execute_session(
                "implement_plan",
                ImplementRequest(
                    sandbox_id=sandbox_id,
                    issue=issue,
                    target=self.target,
                    clarifications=tuple(self._clarifications),
                ),
                result_type=SessionResult,
                start_to_close_timeout=timedelta(minutes=35),
            )
        else:
            try:
                session = await execute_session(
                    "implement_fix",
                    FixRequest(
                        sandbox_id=sandbox_id,
                        issue=issue,
                        analysis=fix.analysis,
                        plan=fix.plan or "",
                        target=self.target,
                        clarifications=tuple(self._clarifications),
                        attempt=attempt,
                    ),
                    result_type=SessionResult,
                    start_to_close_timeout=timedelta(minutes=35),
                )
            except ActivityError as error:
                return TestRunResult(
                    passed=False, output=f"implement_fix falhou: {failure_message(error)}"
                )
        return session, await self._run_tests(sandbox_id, attempt or None)

    async def _analysis_session(
        self, issue: PlanIssueInput, state: str, test_output: str, attempts: list[FixAttempt]
    ) -> FixAnalysis | str | None:
        """Análise da falha; se a sessão falhar, devolve a mensagem (str) para o loop seguir.
        Falhas de sandbox/clone ainda falham o workflow. Sessão interrompida repete num sandbox
        novo, sem checkpoint (o repo da análise é descartável). None = a issue saiu de `state`
        (parou)."""
        return await self._with_interruptions(
            issue,
            state,
            "análise",
            lambda: self._analysis_session_once(issue, test_output, attempts),
        )

    async def _analysis_session_once(
        self, issue: PlanIssueInput, test_output: str, attempts: list[FixAttempt]
    ) -> FixAnalysis | str:
        sandbox_id = await self._create_sandbox(issue)
        try:
            await self._clone_branch(sandbox_id, issue)
            try:
                return await execute_session(
                    "analyze_failure",
                    AnalyzeRequest(
                        sandbox_id=sandbox_id,
                        issue=issue,
                        test_output=test_output,
                        target=self.target,
                        attempts=tuple(attempts),
                        clarifications=tuple(self._clarifications),
                    ),
                    result_type=FixAnalysis,
                    start_to_close_timeout=timedelta(minutes=30),
                )
            except ActivityError as error:
                return f"análise falhou: {failure_message(error)}"
        finally:
            await self._kill_sandbox(sandbox_id)

    async def _ask(
        self,
        issue: PlanIssueInput,
        question: str,
        state: str,
        *,
        reason: QuestionReason,
        label: str | None = None,
        files: tuple[str, ...] = (),
        sha: str | None = None,
    ) -> bool:
        """Pergunta no Linear e espera o reply na thread. False = issue saiu de `state`.
        `label` (padrão: a própria pergunta) é o que fica nas clarificações dos prompts.
        Grava a pergunta e a resposta como eventos (PER-18); `reason`, `files` e `sha` vão no
        evento da pergunta. Publica a espera (FactoryWaiting e o motivo) depois do evento e a
        tira antes de voltar."""
        comment_id = str(workflow.uuid4())
        # Antes do post: um reply rápido já encontra a pergunta pendente.
        self._pending_question = comment_id
        self._answer = None
        posted_id: str = await workflow.execute_activity(
            "post_comment",
            CommentRequest(issue.issue_id, comment_id, format_question(question, state)),
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
            result_type=str,
        )
        # O id que vale é o do Linear; um reply que já chegou pelo id gerado não se perde.
        if posted_id and posted_id != comment_id:
            self._pending_question = posted_id
        deadline = workflow.now() + HUMAN_ANSWER_TIMEOUT
        question_key = await record_event(
            issue.issue_id,
            EventKind.QUESTION,
            EventLevel.WARNING,
            label or question,
            detail=question,
            reason=reason,
            comment_id=self._pending_question,
            expires_at=deadline,
            files=files,
            sha=sha,
        )
        publish_waiting(str(reason))
        while self._answer is None:
            remaining = deadline - workflow.now()
            if remaining <= timedelta(0):
                raise ApplicationError(
                    f"{issue.identifier}: sem resposta em {HUMAN_ANSWER_TIMEOUT.days} dias",
                    non_retryable=True,
                )
            try:
                await workflow.wait_condition(
                    lambda: self._answer is not None,
                    timeout=min(ANSWER_POLL_INTERVAL, remaining),
                )
            except asyncio.TimeoutError:
                if not await self._still_in(issue, state):
                    self._pending_question = None
                    publish_answered()
                    return False
        await record_event(
            issue.issue_id,
            EventKind.ANSWER,
            EventLevel.INFO,
            self._answer,
            question_key=question_key,
        )
        self._clarifications.append(Clarification(label or question, self._answer))
        self._pending_question = None
        publish_answered()
        return True

    def _publish_fix_attempt(self, n: int) -> None:
        """Publica a tentativa de correção do loop de testes vermelhos (FactoryAttempt)."""
        publish_attempt(n)

    async def _fix_until_green(
        self, issue: PlanIssueInput, outcome: SessionOutcome, state: str
    ) -> TestRunResult | None:
        """Loop de testes vermelhos: analisar → planejar → corrigir → testar até ficar verde.
        Sessão bloqueada (negativa ou vermelho sem mudança) vira pergunta, e a resposta roda
        **uma** nova sessão igual; se ela bloquear de novo, pergunta de novo.
        Estagnação (PER-49): duas correções seguidas com a mesma assinatura de falha viram
        pergunta antes de MAX_FIX_ATTEMPTS. Qualquer resposta reinicia as duas contagens.
        Devolve o resultado verde, ou None se a issue saiu de `state` (parou)."""
        attempts: list[FixAttempt] = []
        round_start = 0
        while True:
            if outcome.blocked:
                question = blocked_question(issue, outcome, state)
                if not await self._ask(
                    issue,
                    question,
                    state,
                    reason=QuestionReason.BLOCKED,
                    label=blocked_label(outcome),
                ):
                    return None
                # A resposta zera a trava de MAX_FIX_ATTEMPTS, como a pergunta de travamento.
                round_start = len(attempts)
                fix = outcome.fix
                attempt = 0 if fix is None else len(attempts) + 1
                if fix is not None:
                    self._publish_fix_attempt(len(attempts) + 1 - round_start)
                repeated = await self._implement_session(issue, state, attempt=attempt, fix=fix)
                if repeated is None:
                    return None
                outcome = repeated
                if fix is not None:
                    attempts.append(fix_attempt(attempt, fix, outcome))
                continue
            tests = outcome.tests
            if tests.passed:
                return tests
            if not await self._still_in(issue, state):
                workflow.logger.info("%s saiu de %s; para a correção", issue.identifier, state)
                return None
            if stagnant(attempts[round_start:]):
                last = attempts[-1]
                label = STAGNATION_QUESTION.format(a=last.number - 1, b=last.number)
                if not await self._ask(
                    issue,
                    stagnation_question(last, tests),
                    state,
                    reason=QuestionReason.FIX_LIMIT,
                    label=label,
                ):
                    return None
                round_start = len(attempts)
            if len(attempts) - round_start >= MAX_FIX_ATTEMPTS:
                n = len(attempts) - round_start
                question = stuck_question(n, attempts[-1], tests.output)
                if not await self._ask(
                    issue,
                    question,
                    state,
                    reason=QuestionReason.FIX_LIMIT,
                    label=STUCK_QUESTION.format(n=n),
                ):
                    return None
                round_start = len(attempts)
            analysis = await self._analysis_session(
                issue, state, tests.output, attempts[-ATTEMPTS_IN_PROMPT:]
            )
            if analysis is None:
                return None
            if isinstance(analysis, str):
                # Sessão de análise falhou: conta tentativa (trava de custo) e reanalisa.
                attempts.append(
                    FixAttempt(len(attempts) + 1, analysis[:ANALYSIS_CAP], tests.output)
                )
                continue
            if analysis.question:
                if not await self._ask(
                    issue, analysis.question, state, reason=QuestionReason.DECISION
                ):
                    return None
                # Reanalisa com a resposta; pergunta não conta tentativa.
                continue
            attempt = len(attempts) + 1
            self._publish_fix_attempt(len(attempts) + 1 - round_start)
            fixed = await self._implement_session(issue, state, attempt=attempt, fix=analysis)
            if fixed is None:
                return None
            outcome = fixed
            attempts.append(fix_attempt(attempt, analysis, outcome))
