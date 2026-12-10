import asyncio
import functools
import re
import shlex
import textwrap
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any, TypeVar

from e2b import AsyncSandbox, CommandExitException, FileNotFoundException, TimeoutException
from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.config import PROVIDERS, FactorySettings
from software_factory.orchestration.failure_signature import (
    failure_summary,
    TIMEOUT_SIGNATURE_TEXT,
    failed_test_names,
    failure_signature,
)
from software_factory.orchestration.interruptions import USAGE_LIMIT_MAX_AHEAD, session_interrupted_error
from software_factory.github.client import TokenProvider
from software_factory.orchestration.log_store import (
    LogStore,
    SessionLogEnd,
    SessionLogStart,
    SessionStatus,
    TestRunEnd,
    TestRunStart,
    TestRunStatus,
)
from software_factory.orchestration.notify_activities import UsageAlertNotifier
from software_factory.orchestration.session_log import (
    LogEntry,
    LogLevel,
    SessionLogWriter,
    TestOutputLog,
    finish_line,
    redact_log,
)
from software_factory.orchestration.token_store import SessionRecord, TokenStore
from software_factory.orchestration.token_usage import order_providers, stage_for_workflow
from software_factory.providers.base import (
    PROVIDER_USAGE_LIMIT,
    AIProvider,
    LimitReason,
    LogFormatter,
    Access,
    SessionKind,
    SessionMeter,
    Tool,
    parse_usage_limit,
    read_only,
    usage_limit_error,
    write,
)
from software_factory.providers.config_store import MasterKeyMissing, ProviderConfig
from software_factory.providers.limit_store import ProviderLimit, ProviderLimitStore
from software_factory.providers.registry import ProviderRegistry
from software_factory.providers.secrets import SecretDecryptError
from software_factory.providers.selection import ProviderChoice, choose_provider
from software_factory.orchestration.plan_split import SPLIT_SECTION_FORMAT
from software_factory.orchestration.models import (
    SplitLimits,
    ProviderAvailability,
    ProviderAvailabilityRequest,
    AnalyzeRequest,
    CloneBranchRequest,
    CloneRepoRequest,
    Clarification,
    CommitImplementationRequest,
    CommitPlanRequest,
    ConflictResolution,
    FixAnalysis,
    FixAttempt,
    FixRequest,
    ImplementRequest,
    PlanIssueInput,
    PlanRequest,
    RepoTarget,
    ResolveConflictsRequest,
    RunTestsRequest,
    SessionResult,
    StopSessionRequest,
    TestRunResult,
    format_denials,
)

T = TypeVar("T")

REPO_DIR = "/home/user/repo"
# Provider-neutro: em alguns provedores a sessão só lê o repo e o teste não consegue gravar cache.
READ_ONLY_REPO_NOTE = (
    "Se o repositório estiver somente leitura no seu sandbox, rode os testes com caches em /tmp "
    "(ex.: `XDG_CACHE_HOME=/tmp/cache UV_CACHE_DIR=/tmp/uv-cache PYTHONDONTWRITEBYTECODE=1 "
    "PYTEST_ADDOPTS='-p no:cacheprovider'`); erros \"Read-only file system\" vêm do sandbox, "
    "não do código — não os trate como causa da falha."
)
# Sessões repetidas depois de uma interrupção (PER-19) continuam dos checkpoints `wip`.
RESUME_NOTE = (
    "A branch pode ter trabalho parcial de uma sessão interrompida (commits `wip: ...`). "
    "Antes de começar, confira `git log`, `git status` e o diff contra o plano, e continue "
    "de onde parou, sem refazer o que já está feito."
)
PROMPT_PATH = "/home/user/prompt.md"
IMPLEMENT_PROMPT_PATH = "/home/user/implement-prompt.md"
ANALYZE_PROMPT_PATH = "/home/user/analyze-prompt.md"
FIX_PROMPT_PATH = "/home/user/fix-prompt.md"
CONFLICT_PROMPT_PATH = "/home/user/conflict-prompt.md"
# Arquivos da análise da falha, fora do repo (nunca commitados).
FIX_DIR = "/home/user/fix"
ANALYSIS_PATH = f"{FIX_DIR}/analysis.md"
FIX_PLAN_PATH = f"{FIX_DIR}/plan.md"
QUESTION_PATH = f"{FIX_DIR}/question.md"
PLANS_DIR = "docs/superpowers/plans"
# O identifier vai para caminho e comando shell: só o formato do Linear (ENG-12).
IDENTIFIER_RE = re.compile(r"[A-Za-z0-9]+-[0-9]+")
# Hobby do E2B permite ~1h contínua; o sandbox precisa durar mais que qualquer activity.
SANDBOX_TIMEOUT_S = 55 * 60
PLAN_COMMAND_TIMEOUT_S = 40 * 60
# Implementação + testes cabem na vida do sandbox junto com clone e commit.
IMPLEMENT_COMMAND_TIMEOUT_S = 30 * 60
TEST_COMMAND_TIMEOUT_S = 10 * 60
ANALYZE_COMMAND_TIMEOUT_S = 25 * 60
TEST_OUTPUT_TAIL = 4000
HEARTBEAT_INTERVAL_S = 30
# Teto para as notificações de uso terminarem antes da activity devolver.
NOTIFY_WAIT_S = 30
GIT_COMMAND_TIMEOUT_S = 60
CLONE_BRANCH_DEPTH = 50
# commit/push com hooks desligados: hooks plantados em .git/hooks (o Claude teve Bash) não rodam
# com o token no ambiente.
GIT_NO_HOOKS = "git -c core.hooksPath=/dev/null"
GIT_AUTHOR_NAME = "software-factory"
GIT_AUTHOR_EMAIL = "software-factory@users.noreply.github.com"


def session_status(error: BaseException | None) -> SessionStatus:
    """Status final da sessão pela exceção que terminou `_run_session` (None: completou)."""
    if error is None:
        return SessionStatus.COMPLETED
    if isinstance(error, TimeoutException):
        return SessionStatus.TIMEOUT
    if isinstance(error, asyncio.CancelledError):
        return SessionStatus.INTERRUPTED
    return SessionStatus.FAILED


def _test_end_line(
    status: TestRunStatus, duration: float, exit_code: int | None, failing_count: int | None
) -> LogEntry:
    """Última linha do log dos testes."""
    elapsed = f"{duration:.1f}s"
    if status == TestRunStatus.PASSED:
        return LogEntry(LogLevel.INFO, f"Tests passed · {elapsed}")
    if status == TestRunStatus.TIMEOUT:
        return LogEntry(LogLevel.ERROR, f"Tests timed out after {TEST_COMMAND_TIMEOUT_S // 60} min")
    if status == TestRunStatus.INTERRUPTED:
        return LogEntry(LogLevel.WARN, f"Tests interrupted · {elapsed}")
    parts = ["Tests failed"]
    if exit_code is not None:
        parts.append(f"exit {exit_code}")
    if failing_count:
        parts.append(f"{failing_count} failing")
    return LogEntry(LogLevel.ERROR, " · ".join([*parts, elapsed]))


async def _finish_despite_cancel(finish: Awaitable[None]) -> bool:
    """Roda `finish` até o fim mesmo se a activity for cancelada de novo no meio (a linha do log
    não fica `running`); devolve True se chegou um cancelamento, que o chamador re-levanta."""
    task = asyncio.ensure_future(finish)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    return cancelled


def _log_identity(info: Any) -> dict[str, Any]:
    """Campos de identidade comuns de `session_logs` e `test_runs` (issue, etapa, workflow)."""
    stage = stage_for_workflow(info.workflow_id)
    return {
        "issue_id": stage[1] if stage else None,
        "stage": stage[0] if stage else None,
        "workflow_id": info.workflow_id,
        "run_id": info.workflow_run_id,
        "activity": info.activity_type,
        "attempt": info.attempt,
    }


def plan_path(identifier: str) -> str:
    """Caminho do plano relativo ao repo; rejeita identifiers fora do formato do Linear."""
    if not IDENTIFIER_RE.fullmatch(identifier):
        raise ApplicationError(f"identifier inválido: {identifier!r}", non_retryable=True)
    return f"{PLANS_DIR}/{identifier}.md"


def plan_branch(identifier: str) -> str:
    plan_path(identifier)
    return f"factory/{identifier}"


def plan_access(identifier: str) -> Access:
    # O Claude só escreve o plano.
    return read_only(editable_file=f"{REPO_DIR}/{plan_path(identifier)}", kind=SessionKind.PLAN)


# Análise da falha: pode rodar testes e escrever em FIX_DIR; as mudanças no repo são descartadas.
ANALYZE_ACCESS = read_only(
    Tool.EDIT, Tool.WRITE, Tool.SHELL, output_dir=FIX_DIR, kind=SessionKind.ANALYZE
)
# Sessões que escrevem código (implement_plan, implement_fix, resolve_conflicts e
# REVIEW_FIX_ACCESS em review_activities): bypass no Claude (ver BYPASS_PERMISSIONS em
# providers/claude_code.py). Um perfil por tipo, para cada uma ter o próprio modelo.
IMPLEMENT_ACCESS = write(kind=SessionKind.IMPLEMENT)
FIX_ACCESS = write(kind=SessionKind.FIX)
CONFLICTS_ACCESS = write(kind=SessionKind.RESOLVE_CONFLICTS)


def _split_instruction(limits: SplitLimits) -> str:
    """Item do prompt do plano que pede a seção de divisão (PER-50); vazio sem limites."""
    if not limits.enabled:
        return ""
    active = []
    if limits.max_tasks > 0:
        active.append(f"{limits.max_tasks} tarefas")
    if limits.max_files > 0:
        active.append(f"{limits.max_files} arquivos distintos")
    return f"""- Se o plano passar de {" ou ".join(active)}, termine-o com a seção abaixo, que
  propõe dividir a issue em issues menores: partes na ordem de dependência, cada tarefa em
  exatamente uma parte (pelos números de `### Task N`), cada parte entregável e testável sozinha.

```markdown
{SPLIT_SECTION_FORMAT}
```
"""


def build_plan_prompt(
    issue: PlanIssueInput, output_path: str | None = None, limits: SplitLimits = SplitLimits()
) -> str:
    if output_path:
        where = (
            f"- Salve o plano exatamente em `{output_path}` (substitui o caminho padrão da skill)."
            f"\n- O repositório está em `{REPO_DIR}` (só leitura)."
        )
    else:
        where = f"- Salve o plano exatamente em `{plan_path(issue.identifier)}` (substitui o caminho padrão da skill)."
    return f"""Use a skill `writing-plans` para escrever o plano de implementação da issue abaixo.

- A issue é a spec: no campo **Spec:** do cabeçalho, use "Issue {issue.identifier} ({issue.url or "-"})".
{where}
- Não altere nenhum outro arquivo.
- Pule a seção "Execution Handoff": não faça perguntas; termine assim que o plano
  estiver salvo e revisado.
{_split_instruction(limits)}
## Issue {issue.identifier}: {issue.title}

URL: {issue.url or "-"}

{issue.description or "(sem descrição)"}
"""


def build_implement_prompt(
    issue: PlanIssueInput,
    test_command: str,
    clarifications: tuple[Clarification, ...] = (),
    *,
    skills_dir: str,
) -> str:
    path = plan_path(issue.identifier)
    return f"""Implemente a issue abaixo seguindo o plano de implementação em `{path}`.

- Leia o plano inteiro e implemente todas as tarefas, na ordem, seguindo os passos de cada
  uma (TDD: teste primeiro, ver falhar, implementar, ver passar).
- Os testes do repo rodam com `{test_command}`; rode até ficar verde antes de terminar.
- Faça um commit local por tarefa concluída.
- Não edite o plano (nem marque os checkboxes); ele é a base da autoreview.
- **Não** faça `git push` nem mexa em remotes; o push é feito depois, fora daqui.
- {PROTECTED_AGENT_CONFIG}
- {RESUME_NOTE}
- Não faça perguntas; termine com um resumo do que foi implementado e da autoreview.
- Respeite as decisões da pessoa listadas abaixo, se houver.

{_self_review_section(
        skills_dir,
        f"o commit que criou o plano: `git log --diff-filter=A --format=%H -1 -- {path}`",
        f"o plano em `{path}` e a issue abaixo",
        test_command,
    )}{_clarifications_section(clarifications)}{_issue_section(issue)}"""


PROTECTED_AGENT_CONFIG = (
    "Não edite `.claude/settings*.json`, `.codex/` nem hooks (do agente ou do git), a menos "
    "que a issue peça explicitamente."
)

_NO_TEST_TAMPERING = (
    "Proibido apagar, pular ou afrouxar testes (nada de `skip`, `xfail`, remover asserts) "
    "e proibido mudar o `.factory.toml`: a correção tem de estar no código, não nos testes."
)

SECURITY_CHECKLIST = """- injeção (shell, SQL, template);
- segredos em código ou em log;
- validação de entrada vinda de fora (webhook, HTTP, arquivo, variável de ambiente);
- path traversal;
- SSRF;
- desserialização insegura;
- autenticação e autorização;
- dependência nova (necessária? confiável? versão fixada?);
- testes apagados, pulados ou afrouxados (`skip`, `xfail`, asserts removidos, comando de testes alterado)."""


def _self_review_section(skills_dir: str, base: str, requirements: str, test_command: str) -> str:
    checklist = textwrap.indent(SECURITY_CHECKLIST, "   ")
    return f"""## Autoreview (depois dos testes verdes)

Com os testes verdes, antes de terminar, revise o seu próprio trabalho **uma passada só**, com os
mesmos critérios da review automática que a PR vai ter:

1. Leia `{skills_dir}/requesting-code-review/code-reviewer.md` e faça **você mesmo** a review
   descrita no prompt do template, **sem despachar subagente**, sobre `git diff BASE_SHA..HEAD`.
   Preencha os placeholders assim:
   - DESCRIPTION: a issue abaixo.
   - PLAN_OR_REQUIREMENTS: {requirements}.
   - BASE_SHA: {base}.
   - HEAD_SHA: `HEAD`.
   O "somente leitura" do template vale só para a review; depois dela, corrija.
2. No mesmo diff, confira o checklist de segurança:
{checklist}
3. Corrija cada achado Critical ou Important com TDD, rode `{test_command}` até ficar verde de novo
   e faça commit local. Achados Minor ficam como estão. {_NO_TEST_TAMPERING}
4. Não revise de novo depois de corrigir: é uma passada só.
5. No resumo final, inclua a seção "Autoreview": os achados (ou "nenhum") e o que foi corrigido."""


def _fence(text: str) -> str:
    # Cerca mais longa que qualquer sequência de crases da saída, para não fechar o bloco antes.
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def _issue_section(issue: PlanIssueInput) -> str:
    return f"""## Issue {issue.identifier}: {issue.title}

URL: {issue.url or "-"}

{issue.description or "(sem descrição)"}
"""


def _clarifications_section(clarifications: tuple[Clarification, ...]) -> str:
    if not clarifications:
        return ""
    items = "\n\n".join(f"- Pergunta: {c.question}\n  Resposta: {c.answer}" for c in clarifications)
    return f"## Decisões da pessoa\n\n{items}\n\n"


def _attempt_section(attempt: FixAttempt) -> str:
    text = f"### Tentativa #{attempt.number}\n\nAnálise:\n\n{attempt.analysis}\n\n"
    if attempt.summary:
        text += f"Resumo final da sessão de correção:\n\n{_fence(attempt.summary)}\n\n"
    if attempt.denied:
        text += (
            "O Claude Code negou estas ferramentas na sessão de correção (a mudança não foi "
            f"feita): {format_denials(attempt.denied)}\n\n"
        )
    if not attempt.changed:
        text += "A sessão de correção não mudou nenhum arquivo.\n\n"
    return text + f"Saída dos testes depois da correção:\n\n{_fence(attempt.test_output)}"


def build_analyze_prompt(request: AnalyzeRequest, test_command: str) -> str:
    issue = request.issue
    attempts = ""
    if request.attempts:
        items = "\n\n".join(_attempt_section(a) for a in request.attempts)
        attempts = f"## Tentativas anteriores\n\n{items}\n\n"
    return f"""Os testes do repo falharam depois da implementação da issue abaixo. Ache a causa raiz e planeje a correção.

O repositório está em `{REPO_DIR}`: rode `git` e os testes lá. {READ_ONLY_REPO_NOTE}
A branch pode ter trabalho parcial de uma sessão interrompida (commits `wip: ...`): confira
`git log` e o diff contra o plano original antes de investigar; o objetivo continua sendo achar
a causa raiz da falha.

1. Use a skill `systematic-debugging` para achar a **causa raiz** da falha, seguindo as fases de
   investigação. Pode rodar `{test_command}` e qualquer outro comando. **Não corrija nada no
   repo**: as mudanças feitas aqui são descartadas.
2. Salve a análise (causa raiz, evidências e decisões tomadas) em `{ANALYSIS_PATH}`.
3. Depois use a skill `writing-plans` para escrever o plano de correção em `{FIX_PLAN_PATH}`
   (substitui o caminho padrão da skill). No campo **Spec:** do cabeçalho, use `{ANALYSIS_PATH}`
   e a issue {issue.identifier}. Pule a seção "Execution Handoff".
4. Decida sozinho e registre a decisão na análise. **Só** se a correção exigir uma decisão grande
   (mudar o escopo ou os requisitos da issue, mudar a arquitetura do plano original
   `{plan_path(issue.identifier)}`, mudar o comportamento esperado por testes existentes,
   adicionar dependência, migração de dados), escreva em `{QUESTION_PATH}` a pergunta com as
   opções e a sua recomendação, e **não** escreva o plano de correção.
5. {_NO_TEST_TAMPERING} Nenhuma proposta de correção pode incluir isso.
6. Não faça perguntas interativas; termine com um resumo.

## Saída dos testes (`{test_command}`)

{_fence(request.test_output)}

{attempts}{_clarifications_section(request.clarifications)}{_issue_section(issue)}"""


def build_fix_prompt(request: FixRequest, test_command: str, *, skills_dir: str) -> str:
    return f"""Implemente a correção dos testes que falharam na issue abaixo, seguindo o plano em
`{FIX_PLAN_PATH}` (a análise da causa raiz está em `{ANALYSIS_PATH}`).

- Leia o plano e a análise inteiros e implemente as tarefas na ordem, com TDD (teste primeiro,
  ver falhar, implementar, ver passar).
- Os testes do repo rodam com `{test_command}`; rode até ficar verde antes de terminar.
- Faça um commit local por tarefa concluída.
- **Não** faça `git push` nem mexa em remotes; o push é feito depois, fora daqui.
- {_NO_TEST_TAMPERING}
- {PROTECTED_AGENT_CONFIG}
- {RESUME_NOTE}
- Respeite as decisões da pessoa listadas abaixo, se houver.
- Não faça perguntas; termine com um resumo do que foi corrigido e da autoreview.

{_self_review_section(
        skills_dir,
        "o `HEAD` de antes da sua primeira mudança (rode `git rev-parse HEAD` antes de começar e guarde)",
        f"o plano de correção em `{FIX_PLAN_PATH}`, a análise em `{ANALYSIS_PATH}` e a issue abaixo",
        test_command,
    )}{_clarifications_section(request.clarifications)}{_issue_section(request.issue)}"""


def build_resolve_conflicts_prompt(
    request: ResolveConflictsRequest, conflicted: tuple[str, ...]
) -> str:
    branch = plan_branch(request.issue.identifier)
    base = request.base_branch
    files = "\n".join(f"- `{path}`" for path in conflicted)
    return f"""A branch `{branch}` (implementação da issue abaixo) está no meio de um merge de `origin/{base}`
(a branch default do repo), e o merge tem conflitos. Resolva os conflitos.

Arquivos em conflito:

{files}

- Resolva **todos** os marcadores de conflito (`<<<<<<<`, `=======`, `>>>>>>>`) preservando a
  intenção dos dois lados: o que a branch default mudou e o que a implementação da issue faz
  (o plano está em `{plan_path(request.issue.identifier)}`).
- Depois de resolver cada arquivo, marque-o com `git add <arquivo>`.
- Pode rodar os testes do repo (`{request.target.test_command}`) para conferir a resolução.
- **Não** faça `git commit`, `git merge --abort`, `git reset` nem `git push`, e não mexa em
  remotes: o commit do merge e o push são feitos depois, fora daqui.
- Não mude nada além do necessário para resolver os conflitos.
- {_NO_TEST_TAMPERING}
- {PROTECTED_AGENT_CONFIG} Fora dos arquivos em conflito, não edite nada sob `.claude/`.
- Respeite as decisões da pessoa listadas abaixo, se houver.
- Não faça perguntas; termine com um resumo de como resolveu cada conflito.

{_clarifications_section(request.clarifications)}{_issue_section(request.issue)}"""


@asynccontextmanager
async def _keep_alive() -> AsyncIterator[None]:
    """Heartbeat periódico da activity enquanto o bloco roda (um comando pode ficar sem stdout)."""

    async def beat() -> None:
        while True:
            activity.heartbeat()
            await asyncio.sleep(HEARTBEAT_INTERVAL_S)

    task = asyncio.create_task(beat())
    try:
        yield
    finally:
        task.cancel()


async def _run_with_heartbeat(
    sandbox: Any,
    cmd: str,
    timeout: int,
    on_line: Callable[[str], None] | None = None,
    envs: dict[str, str] | None = None,
    on_stderr: Callable[[str], None] | None = None,
) -> Any:
    """Roda um comando longo em REPO_DIR mantendo o heartbeat da activity.

    `on_line` e `on_stderr` recebem cada chunk do stdout e do stderr (não necessariamente linhas
    inteiras); `envs` vale só para este comando (a credencial da sessão não fica no sandbox)."""

    def on_stdout(chunk: str) -> None:
        activity.heartbeat()
        if on_line:
            on_line(chunk)

    def on_stderr_chunk(chunk: str) -> None:
        activity.heartbeat()
        if on_stderr:
            on_stderr(chunk)

    async with _keep_alive():
        return await sandbox.commands.run(
            cmd,
            cwd=REPO_DIR,
            on_stdout=on_stdout,
            on_stderr=on_stderr_chunk,
            timeout=timeout,
            envs=envs,
        )


@contextmanager
def _interrupted_on_shutdown() -> Iterator[None]:
    """Cancelamento por shutdown do worker em qualquer ponto de uma activity de sessão (prepare,
    connect, prompt, testes) vira `SessionInterrupted`: sem isso o Core o reporta como falha comum
    e a sessão contaria como tentativa (ou falharia o workflow). O checkpoint, quando cabe, é do
    `_run_session_or_checkpoint`; cancelamento sem shutdown propaga."""
    try:
        yield
    except asyncio.CancelledError:
        if activity.is_worker_shutdown():
            raise session_interrupted_error() from None
        raise


def _session_activity(fn: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
    """Decorador (abaixo do `@activity.defn`) que roda a activity dentro de
    `_interrupted_on_shutdown`."""

    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> T:
        with _interrupted_on_shutdown():
            return await fn(*args, **kwargs)

    return wrapper


async def prepare_with_heartbeat(provider: AIProvider, sandbox: Any) -> None:
    """`provider.prepare_sandbox` com o heartbeat da activity (a instalação pode demorar)."""
    async with _keep_alive():
        await provider.prepare_sandbox(sandbox)


def _auth_kind(provider: AIProvider) -> str | None:
    """`auth_kind` do provedor como texto do banco (PER-72); nunca levanta (None = desconhecido)."""
    try:
        value = getattr(provider, "auth_kind", None)
    except Exception:
        activity.logger.warning("falha ao ler o tipo de credencial da sessão", exc_info=True)
        return None
    return str(value) if value is not None else None


def _plausible_reset(resets_at: int | None, now: datetime) -> int | None:
    """`resets_at` ausente, passado ou além de `USAGE_LIMIT_MAX_AHEAD` (ms, lixo) vira None."""
    if resets_at is not None and now.timestamp() < resets_at <= (now + USAGE_LIMIT_MAX_AHEAD).timestamp():
        return resets_at
    return None


@dataclass(frozen=True)
class SessionProvider:
    """Provedor escolhido para a sessão; `failover_from` é o primário pulado por limite (PER-41)."""

    provider: AIProvider
    failover_from: str | None = None


class SandboxActivities:
    def __init__(
        self,
        settings: FactorySettings,
        tokens: TokenProvider,
        sandbox_cls: Any = AsyncSandbox,
        usage_notifier: UsageAlertNotifier | None = None,
        token_store: TokenStore | None = None,
        provider: AIProvider | None = None,
        registry: ProviderRegistry | None = None,
        limit_store: ProviderLimitStore | None = None,
        log_store: LogStore | None = None,
    ) -> None:
        if provider is None and registry is None:
            raise ValueError("SandboxActivities precisa de provider ou registry")
        self.settings = settings
        # `provider` fixo (testes) ou resolvido pelo registry no início de cada sessão: a config e
        # a credencial podem mudar entre sessões sem reiniciar o worker.
        self._provider = provider
        self.registry = registry
        self.tokens = tokens
        self.sandbox_cls = sandbox_cls
        self.usage_notifier = usage_notifier
        self.token_store = token_store
        self.limit_store = limit_store
        # Log ao vivo das sessões (PER-25): arquivos em `settings.log_dir` (None desliga).
        self.log_store = log_store

    def _usable(self, provider: str) -> bool:
        """Tem credencial utilizável (sem decifrar o que não abre). Só para o fallback."""
        assert self.registry is not None
        try:
            return self.registry.credential(provider) is not None
        except (MasterKeyMissing, SecretDecryptError):
            return False

    def _choose(self, failed: ProviderLimit | None = None) -> ProviderChoice:
        """Escolhe o provedor pela config e pelos limites ativos agora (síncrono: lê o banco).

        `failed` sobrepõe o limite gravado do seu provedor: o erro que acabou de acontecer vale
        mesmo se não foi gravado. Com `provider` fixo (testes), devolve sempre ele."""
        if self._provider is not None:
            config = ProviderConfig(self._provider.name)
            fixed = {failed.provider: failed} if failed is not None else {}
            return choose_provider(config, fixed, datetime.now(UTC), usable=lambda _: False)
        assert self.registry is not None
        config = self.registry.config()
        now = datetime.now(UTC)
        limits: dict[str, ProviderLimit | None] = {}
        for provider in (config.primary, config.fallback):
            if provider is None:
                continue
            limit = None
            if self.limit_store is not None:
                try:
                    limit = self.limit_store.active(provider, now)
                except Exception:
                    activity.logger.warning("falha ao ler o limite do provedor", exc_info=True)
            limits[provider] = limit
        if failed is not None:
            limits[failed.provider] = failed
        return choose_provider(config, limits, now, usable=self._usable)

    async def _session_provider(self) -> SessionProvider:
        """Provedor da sessão: o fixo ou o elegível agora (lê config e limites do banco).

        Sem nenhum elegível com crédito levanta `ProviderUsageLimit` (o workflow pausa) sem gravar
        limite novo: nenhuma sessão rodou."""
        if self._provider is not None:
            return SessionProvider(self._provider)
        assert self.registry is not None
        choice = await asyncio.to_thread(self._choose)
        if choice.provider is None:
            # O erro descreve o limite do primeiro bloqueado (o reset dele, não o menor): o
            # workflow consulta `provider_availability`, que acha o menor entre todos.
            first = choice.blocked[0]
            reason, resets_at = LimitReason.UNKNOWN, None
            if self.limit_store is not None:
                try:
                    limit = await asyncio.to_thread(
                        self.limit_store.active, first, datetime.now(UTC)
                    )
                    if limit is not None:
                        reason, resets_at = limit.reason, limit.resets_at
                except Exception:
                    activity.logger.warning("falha ao ler o limite do provedor", exc_info=True)
            raise usage_limit_error(
                first, resets_at, "nenhum provedor elegível com crédito", reason=reason
            )
        provider = await asyncio.to_thread(self.registry.build, choice.provider)
        if choice.failover_from is not None:
            activity.logger.info(
                "failover from %s: sessão no %s", choice.failover_from, choice.provider
            )
        return SessionProvider(provider, choice.failover_from)

    async def _run_session(
        self,
        session: SessionProvider,
        sandbox: Any,
        prompt_path: str,
        access: Access,
        timeout: int,
        round: int | None = None,
    ) -> Any:
        """Roda uma sessão de IA, avisa quando o uso da sessão passa do limiar e grava os tokens
        com o tipo (`access.kind`), a rodada e o `auth_kind` da credencial.

        O log ao vivo (PER-25) e a linha de `sessions` usam a mesma `key`; o log fecha (gzip e
        status) também em erro, timeout e cancelamento, e nunca derruba a sessão.

        A credencial do provedor vai só no `envs` do comando da sessão."""
        provider = session.provider
        notifier = self.usage_notifier
        info = activity.info()
        source = f"{info.workflow_id}/{info.activity_type}"
        watcher = provider.usage_monitor(source) if notifier else None
        meter = provider.token_meter(access.kind)
        cmd = provider.command(prompt_path, access)
        tasks: set[asyncio.Task[bool]] = set()
        key = uuid.uuid4().hex
        secrets: tuple[str, ...] = ()
        writer: SessionLogWriter | None = None
        formatter: LogFormatter | None = None

        def on_line(chunk: str) -> None:
            # Exceção aqui faria o E2B parar de ler o stdout e falhar a sessão.
            try:
                meter.feed(chunk)
            except Exception:
                activity.logger.warning("falha ao contar os tokens da sessão", exc_info=True)
            if writer is not None and formatter is not None:
                try:
                    writer.write_raw(chunk)
                    for entry in formatter.feed(chunk):
                        writer.write(entry)
                except Exception:
                    activity.logger.warning("falha ao gravar o log da sessão", exc_info=True)
            if watcher is None or notifier is None:
                return
            try:
                for alert in watcher.feed(chunk):
                    tasks.add(asyncio.create_task(notifier.notify(alert)))
            except Exception:
                activity.logger.warning("falha ao ler o uso da sessão", exc_info=True)

        outcome: BaseException | None = None
        try:
            if self.settings.log_dir:
                # O log nunca derruba a sessão: falha aqui só deixa o log sem formatter (ou sem log).
                try:
                    secrets = provider.secret_values()
                    writer = SessionLogWriter(self.settings.log_dir, key, secrets=secrets)
                    formatter = provider.log_formatter()
                except Exception:
                    activity.logger.warning("falha ao abrir o log da sessão", exc_info=True)
                if writer is not None:
                    await self._start_session_log(writer, key, provider, info, access, round)
            stdout, failure, result = "", None, None
            log = ""
            started = datetime.now(UTC)
            try:
                result = await _run_with_heartbeat(
                    sandbox, cmd, timeout, on_line=on_line, envs=provider.sandbox_env()
                )
                stdout = result.stdout
            except CommandExitException as error:
                stdout, failure = error.stdout or "", error
            finally:
                # Também em timeout e cancelamento: o log final ainda conta tokens e uso.
                log = await self._finish(provider, sandbox, meter)
                if log:
                    on_line("\n" + (log if log.endswith("\n") else log + "\n"))
                await self._record_session(session, meter, info, access, round, key)
                if tasks:
                    # O aviso nunca derruba a sessão: erros e demora ficam só no log.
                    done, pending = await asyncio.wait(tasks, timeout=NOTIFY_WAIT_S)
                    for task in pending:
                        task.cancel()
                    for task in done:
                        if not task.cancelled() and task.exception():
                            activity.logger.warning(
                                "aviso de uso falhou: %r", task.exception()
                            )
            try:
                provider.check_usage_limit(stdout, log)
            except ApplicationError as error:
                if error.type == PROVIDER_USAGE_LIMIT:
                    await self._record_limit(provider, error)
                raise
            if failure:
                raise failure
            await self._clear_limit(provider, started)
            return result
        except BaseException as exc:
            outcome = exc
            raise
        finally:
            if writer is not None:
                finish = self._finish_session_log(writer, formatter, key, outcome, meter, secrets)
                # Cancelada de novo durante o fim: a exceção da sessão (se houver) continua a que sobe.
                if await _finish_despite_cancel(finish) and outcome is None:
                    raise asyncio.CancelledError()

    async def _start_session_log(
        self,
        writer: SessionLogWriter,
        key: str,
        provider: AIProvider,
        info: Any,
        access: Access,
        round: int | None,
    ) -> None:
        """Linha de início no log e linha `running` em `session_logs`; nunca levanta."""
        try:
            model = provider.model_for(access.kind)
            started = " · ".join(p for p in ("Session started", provider.name, model) if p)
            writer.write(LogEntry(LogLevel.INFO, started))
            if self.log_store is None:
                return
            start = SessionLogStart(
                key=key,
                **_log_identity(info),
                kind=access.kind.value,
                round=round,
                provider=provider.name,
                model=model,
                started_at=datetime.now(UTC).isoformat(),
                log_path=writer.log_path,
                raw_path=writer.raw_path,
            )
            await asyncio.to_thread(self.log_store.start_session, start)
        except Exception:
            activity.logger.warning("falha ao gravar o início do log da sessão", exc_info=True)

    async def _finish_session_log(
        self,
        writer: SessionLogWriter,
        formatter: LogFormatter | None,
        key: str,
        error: BaseException | None,
        meter: SessionMeter,
        secrets: tuple[str, ...],
    ) -> None:
        """Linha de fim, gzip e status final em `session_logs`; nunca levanta."""
        status = session_status(error)
        message = (
            redact_log(str(error), secrets)[:300] if status == SessionStatus.FAILED else None
        )
        try:
            usage = meter.usage()
        except Exception:
            usage = None

        def close() -> tuple[str | None, str | None]:
            writer.write(finish_line(status, usage, message))
            return writer.close()

        log_path, raw_path = writer.log_path, writer.raw_path
        try:
            log_path, raw_path = await asyncio.to_thread(close)
        except Exception:
            activity.logger.warning("falha ao fechar o log da sessão", exc_info=True)
        if self.log_store is None:
            return
        try:
            end = SessionLogEnd(
                key=key,
                finished_at=datetime.now(UTC).isoformat(),
                status=status,
                log_path=log_path,
                raw_path=raw_path,
                skills=formatter.skills() if formatter else (),
                outputs=formatter.outputs() if formatter else (),
                model=usage.model if usage else None,
                error=message,
            )
            await asyncio.to_thread(self.log_store.finish_session, end)
        except Exception:
            activity.logger.warning("falha ao gravar o fim do log da sessão", exc_info=True)

    async def _record_limit(self, provider: AIProvider, error: ApplicationError) -> None:
        """Grava o limite do provedor da sessão; nunca levanta. `resets_at` ausente, passado ou além
        de `USAGE_LIMIT_MAX_AHEAD` vira None: ativo até uma sessão terminar sem limite."""
        if self.limit_store is None:
            return
        try:
            info = parse_usage_limit(error)
            now = datetime.now(UTC)
            limit = ProviderLimit(provider.name, info.reason, _plausible_reset(info.resets_at, now), now)
            await asyncio.to_thread(self.limit_store.record, limit)
        except Exception:
            activity.logger.warning("falha ao gravar o limite do provedor", exc_info=True)

    async def _clear_limit(self, provider: AIProvider, started: datetime) -> None:
        """Limpa o limite detectado antes do início da sessão que terminou sem limite; nunca levanta."""
        if self.limit_store is None:
            return
        try:
            await asyncio.to_thread(self.limit_store.clear, provider.name, started)
        except Exception:
            activity.logger.warning("falha ao limpar o limite do provedor", exc_info=True)

    async def _run_session_or_checkpoint(
        self,
        session: SessionProvider,
        sandbox: Any,
        prompt_path: str,
        access: Access,
        timeout: int,
        identifier: str,
        target: RepoTarget,
        stage: str | None,
        round: int | None = None,
    ) -> Any:
        """`_run_session`; se o worker está desligando (SIGTERM), encerra a IA, faz o checkpoint
        `wip` (só com `stage`: a análise não commita) e termina com `SessionInterrupted`.

        Checkpoint de melhor esforço: falha vira warning e a activity ainda termina interrompida,
        nunca com uma falha que o workflow contaria como tentativa. Cancelamento sem shutdown
        (issue cancelada ou pausada) propaga sem tocar em nada."""
        try:
            return await self._run_session(session, sandbox, prompt_path, access, timeout, round)
        except asyncio.CancelledError:
            if not activity.is_worker_shutdown():
                raise
            try:
                await session.provider.stop_session(sandbox)
            except Exception:
                activity.logger.warning("falha ao encerrar a sessão no shutdown", exc_info=True)
            if stage is not None:
                try:
                    branch = plan_branch(identifier)
                    head = await sandbox.commands.run(
                        f"git rev-parse refs/remotes/origin/{branch}",
                        cwd=REPO_DIR,
                        timeout=GIT_COMMAND_TIMEOUT_S,
                    )
                    await self._commit_and_push(
                        sandbox,
                        identifier,
                        target,
                        head.stdout.strip(),
                        f"wip: {stage} de {identifier} (sessão interrompida)",
                        require_changes=False,
                    )
                except Exception:
                    activity.logger.warning("falha no checkpoint do shutdown", exc_info=True)
            raise session_interrupted_error() from None

    async def _finish(self, provider: AIProvider, sandbox: Any, meter: SessionMeter) -> str:
        """JSONL extra do fim da sessão; nunca levanta."""
        try:
            return await provider.finish_session(sandbox, meter)
        except Exception:
            activity.logger.warning("falha ao ler o fim da sessão", exc_info=True)
            return ""

    async def _record_session(
        self,
        session: SessionProvider,
        meter: SessionMeter,
        info: Any,
        access: Access,
        round: int | None,
        key: str,
    ) -> None:
        """Grava o uso da sessão com a `key` do log dela; nunca levanta (timeout e erro da sessão
        também gravam)."""
        try:
            stage = stage_for_workflow(info.workflow_id)
            usage = meter.usage()
            if self.token_store is None or stage is None or usage is None:
                return
            record = SessionRecord(
                key=key,
                issue_id=stage[1],
                stage=stage[0],
                workflow_id=info.workflow_id,
                run_id=info.workflow_run_id,
                activity=info.activity_type,
                attempt=info.attempt,
                recorded_at=datetime.now(UTC).isoformat(),
                usage=usage,
                provider=session.provider.name,
                failover_from=session.failover_from,
                kind=access.kind.value,
                round=round,
                auth_kind=_auth_kind(session.provider),
            )
            await asyncio.to_thread(self.token_store.record, record)
        except Exception:
            activity.logger.warning("falha ao gravar o uso de tokens da sessão", exc_info=True)

    async def _connect(self, sandbox_id: str) -> Any:
        return await self.sandbox_cls.connect(sandbox_id, api_key=self.settings.e2b_api_key)

    @activity.defn
    async def create_sandbox(self, issue_id: str) -> str:
        # Mesma chave em retry da mesma activity (mesmo sandbox); sessão e execução novas têm outra.
        # O E2B só aceita [a-z0-9-]: junta com hífen e troca o resto por hífen.
        info = activity.info()
        key = f"{info.workflow_id}-{info.workflow_run_id}-{info.activity_id}".lower()
        key = re.sub(r"[^a-z0-9-]", "-", key)
        # Só valida: sem provedor configurado (ou sem nenhum elegível com crédito) falha aqui, sem
        # retry, antes de gastar sandbox. A credencial não vai para o sandbox: cada sessão a passa
        # no `envs` do próprio comando.
        await self._session_provider()
        sandbox = await self.sandbox_cls.create(
            template=self.settings.e2b_template,
            timeout=SANDBOX_TIMEOUT_S,
            metadata={"issue_id": issue_id},
            idempotency_key=key,
            api_key=self.settings.e2b_api_key,
        )
        activity.logger.info("sandbox criado: %s", sandbox.sandbox_id)
        return sandbox.sandbox_id

    @activity.defn
    async def clone_repo(self, request: CloneRepoRequest) -> None:
        repo = request.target.repo
        sandbox = await self._connect(request.sandbox_id)
        if not await sandbox.files.exists(f"{REPO_DIR}/.git"):
            await sandbox.commands.run(
                f"git clone --depth 1 {self._authed_url(repo)} {REPO_DIR}",
                envs=await self._token_env(repo),
                timeout=5 * 60,
            )
        # Também em retry: o Claude roda com Bash e não pode achar o token em .git/config.
        await sandbox.commands.run(
            f"git remote set-url origin https://github.com/{repo}.git",
            cwd=REPO_DIR,
            timeout=GIT_COMMAND_TIMEOUT_S,
        )

    @activity.defn
    async def generate_plan(self, request: PlanRequest) -> str:
        path = plan_path(request.issue.identifier)
        repo_file = f"{REPO_DIR}/{path}"
        session = await self._session_provider()
        provider = session.provider
        out = provider.output_path(repo_file)
        sandbox = await self._connect(request.sandbox_id)
        await prepare_with_heartbeat(provider, sandbox)
        # Plano de uma tentativa anterior: o Write do Claude exigiria Read antes; recomeça limpo.
        if await sandbox.files.exists(out):
            await sandbox.files.remove(out)
        if out != repo_file:
            await sandbox.commands.run(
                f"mkdir -p {shlex.quote(out.rsplit('/', 1)[0])}", timeout=GIT_COMMAND_TIMEOUT_S
            )
        await sandbox.files.write(
            PROMPT_PATH,
            build_plan_prompt(
                request.issue,
                output_path=out if out != repo_file else None,
                limits=request.split_limits,
            ),
        )
        result = await self._run_session(
            session,
            sandbox,
            PROMPT_PATH,
            plan_access(request.issue.identifier),
            PLAN_COMMAND_TIMEOUT_S,
        )
        # O texto final do Claude é só um resumo; o plano é o arquivo salvo.
        provider.parse_result(result.stdout)
        try:
            text = await sandbox.files.read(out)
        except FileNotFoundException:
            raise ApplicationError(f"o agente não salvou o plano em {path}") from None
        if out != repo_file:
            await sandbox.files.write(repo_file, text)
        return text

    @activity.defn
    async def commit_plan(self, request: CommitPlanRequest) -> str:
        path = plan_path(request.identifier)
        branch = plan_branch(request.identifier)
        repo = request.target.repo
        sandbox = await self._connect(request.sandbox_id)
        if not await sandbox.files.exists(f"{REPO_DIR}/{path}"):
            raise ApplicationError(f"plano não encontrado em {path}")
        token_env = await self._token_env(repo)
        url = self._authed_url(repo)

        async def git(cmd: str, **kwargs: Any) -> str:
            result = await sandbox.commands.run(
                cmd, cwd=REPO_DIR, timeout=GIT_COMMAND_TIMEOUT_S, **kwargs
            )
            return result.stdout.strip()

        # O origin não guarda token: ls-remote e push usam a URL autenticada (token em envs=).
        await git(f"git checkout -B {branch}")
        await git(f"git add {path}")
        await git(
            f"git diff --cached --quiet || {GIT_NO_HOOKS}"
            f' -c user.name="{GIT_AUTHOR_NAME}" -c user.email="{GIT_AUTHOR_EMAIL}"'
            f' commit -m "docs: plano de implementação {request.identifier}"'
        )
        local_sha = await git("git rev-parse HEAD")
        remote = await git(f"git ls-remote --heads {url} refs/heads/{branch}", envs=token_env)
        remote_sha = remote.split()[0] if remote else ""
        if remote_sha == local_sha:
            return branch  # retry depois de um push que já aconteceu
        if remote_sha:
            raise ApplicationError(
                f"branch {branch} já existe no remoto com outro conteúdo", non_retryable=True
            )
        await git(f"{GIT_NO_HOOKS} push {url} HEAD:refs/heads/{branch}", envs=token_env)
        return branch

    @staticmethod
    def _authed_url(repo: str) -> str:
        # $GITHUB_TOKEN é expandido pelo shell a partir de envs=; o token nunca vai no comando.
        return f'"https://x-access-token:$GITHUB_TOKEN@github.com/{repo}.git"'

    async def _token_env(self, repo: str) -> dict[str, str]:
        return {"GITHUB_TOKEN": await self.tokens(repo)}

    @activity.defn
    async def clone_branch(self, request: CloneBranchRequest) -> str:
        """Clona factory/<ID> sem deixar o token no origin; retorna o SHA clonado."""
        branch = plan_branch(request.identifier)
        repo = request.target.repo
        sandbox = await self._connect(request.sandbox_id)
        if not await sandbox.files.exists(f"{REPO_DIR}/.git"):
            # Histórico recente para a análise ver o que mudou (sem token no origin, não dá
            # para aprofundar depois). A resolução de conflito pede o histórico inteiro: o raso
            # pode não alcançar o merge-base.
            depth = "" if request.full_history else f"--depth {CLONE_BRANCH_DEPTH} "
            await sandbox.commands.run(
                f"git clone {depth}--branch {branch}"
                f" {self._authed_url(repo)} {REPO_DIR}",
                envs=await self._token_env(repo),
                timeout=5 * 60,
            )

        async def git(cmd: str) -> str:
            result = await sandbox.commands.run(cmd, cwd=REPO_DIR, timeout=GIT_COMMAND_TIMEOUT_S)
            return result.stdout.strip()

        # Também em retry: o Claude roda com Bash e não pode achar o token em .git/config.
        await git(f"git remote set-url origin https://github.com/{repo}.git")
        await git(f'git config user.name "{GIT_AUTHOR_NAME}"')
        await git(f'git config user.email "{GIT_AUTHOR_EMAIL}"')
        return await git(f"git rev-parse refs/remotes/origin/{branch}")

    @activity.defn
    @_session_activity
    async def implement_plan(self, request: ImplementRequest) -> SessionResult:
        session = await self._session_provider()
        provider = session.provider
        sandbox = await self._connect(request.sandbox_id)
        await prepare_with_heartbeat(provider, sandbox)
        await sandbox.files.write(
            IMPLEMENT_PROMPT_PATH,
            build_implement_prompt(
                request.issue,
                request.target.test_command,
                request.clarifications,
                skills_dir=provider.skills_dir,
            ),
        )
        result = await self._run_session_or_checkpoint(
            session,
            sandbox,
            IMPLEMENT_PROMPT_PATH,
            IMPLEMENT_ACCESS,
            IMPLEMENT_COMMAND_TIMEOUT_S,
            request.issue.identifier,
            request.target,
            "implementação",
        )
        return provider.parse_session_result(result.stdout)

    @activity.defn
    @_session_activity
    async def analyze_failure(self, request: AnalyzeRequest) -> FixAnalysis:
        """Acha a causa raiz da falha e escreve o plano de correção (ou uma pergunta)."""
        session = await self._session_provider()
        provider = session.provider
        sandbox = await self._connect(request.sandbox_id)
        await prepare_with_heartbeat(provider, sandbox)
        # Retry e sessões novas não herdam arquivos velhos de análise.
        await sandbox.commands.run(
            f"rm -rf {FIX_DIR} && mkdir -p {FIX_DIR}", timeout=GIT_COMMAND_TIMEOUT_S
        )
        await sandbox.files.write(
            ANALYZE_PROMPT_PATH, build_analyze_prompt(request, request.target.test_command)
        )
        result = await self._run_session_or_checkpoint(
            session,
            sandbox,
            ANALYZE_PROMPT_PATH,
            ANALYZE_ACCESS,
            ANALYZE_COMMAND_TIMEOUT_S,
            request.issue.identifier,
            request.target,
            None,
            # Tentativa que a análise prepara. O workflow manda só as últimas tentativas: o
            # tamanho da tupla não é o número.
            round=request.attempts[-1].number + 1 if request.attempts else 1,
        )
        provider.parse_result(result.stdout)

        async def read_optional(path: str) -> str:
            try:
                return (await sandbox.files.read(path)).strip()
            except FileNotFoundException:
                return ""

        analysis = await read_optional(ANALYSIS_PATH)
        question = await read_optional(QUESTION_PATH)
        if question:
            return FixAnalysis(analysis=analysis, question=question)
        plan = await read_optional(FIX_PLAN_PATH)
        if not analysis or not plan:
            raise ApplicationError(
                f"o agente não salvou a análise em {ANALYSIS_PATH} e o plano em {FIX_PLAN_PATH}"
            )
        return FixAnalysis(analysis=analysis, plan=plan)

    @activity.defn
    @_session_activity
    async def implement_fix(self, request: FixRequest) -> SessionResult:
        session = await self._session_provider()
        provider = session.provider
        sandbox = await self._connect(request.sandbox_id)
        await prepare_with_heartbeat(provider, sandbox)
        await sandbox.files.write(ANALYSIS_PATH, request.analysis)
        await sandbox.files.write(FIX_PLAN_PATH, request.plan)
        await sandbox.files.write(
            FIX_PROMPT_PATH,
            build_fix_prompt(
                request, request.target.test_command, skills_dir=provider.skills_dir
            ),
        )
        result = await self._run_session_or_checkpoint(
            session,
            sandbox,
            FIX_PROMPT_PATH,
            FIX_ACCESS,
            IMPLEMENT_COMMAND_TIMEOUT_S,
            request.issue.identifier,
            request.target,
            "correção",
            round=request.attempt or None,
        )
        return provider.parse_session_result(result.stdout)

    @activity.defn
    async def resolve_conflicts(self, request: ResolveConflictsRequest) -> ConflictResolution:
        """Começa o merge de `origin/<default>` em factory/<ID> (já clonada, com o histórico
        inteiro), deixa o Claude resolver os conflitos e confere que não sobrou nenhum. Não
        commita: o commit do merge e o push são do `commit_implementation`."""
        sandbox = await self._connect(request.sandbox_id)
        repo = request.target.repo
        base = request.base_branch

        async def git(cmd: str, **kwargs: Any) -> str:
            result = await sandbox.commands.run(
                cmd, cwd=REPO_DIR, timeout=GIT_COMMAND_TIMEOUT_S, **kwargs
            )
            return result.stdout.strip()

        async def lines(cmd: str) -> tuple[str, ...]:
            return tuple(line for line in (await git(cmd)).splitlines() if line)

        await git(
            f"git fetch {self._authed_url(repo)} +refs/heads/{base}:refs/remotes/origin/{base}",
            envs=await self._token_env(repo),
        )
        try:
            await git(f"{GIT_NO_HOOKS} merge --no-commit --no-ff origin/{base}")
        except CommandExitException:
            pass  # conflito: os arquivos ficam com os marcadores
        unmerged = "git -c core.quotepath=off diff --name-only --diff-filter=U"
        conflicted = await lines(unmerged)
        if not conflicted:
            return ConflictResolution()
        session = await self._session_provider()
        provider = session.provider
        await prepare_with_heartbeat(provider, sandbox)
        await sandbox.files.write(
            CONFLICT_PROMPT_PATH, build_resolve_conflicts_prompt(request, conflicted)
        )
        result = await self._run_session(
            session, sandbox, CONFLICT_PROMPT_PATH, CONFLICTS_ACCESS, IMPLEMENT_COMMAND_TIMEOUT_S
        )
        session = provider.parse_session_result(result.stdout)
        quoted = " ".join(shlex.quote(path) for path in conflicted)
        unresolved = set(await lines(unmerged))
        unresolved.update(
            await lines(
                "git -c core.quotepath=off grep -l -E '^(<<<<<<<|>>>>>>>)( |$)'"
                f" -- {quoted} || true"
            )
        )
        # O merge tem de seguir em andamento (ou já concluído pelo Claude): um `merge --abort`
        # deixaria a branch sem a default.
        merging = await git(
            "git rev-parse -q --verify MERGE_HEAD >/dev/null && echo yes"
            f" || (git merge-base --is-ancestor origin/{base} HEAD && echo yes || echo no)"
        )
        if merging != "yes":
            unresolved.add(f"(merge de origin/{base} desfeito)")
        return ConflictResolution(conflicted, tuple(sorted(unresolved)), session)

    @activity.defn
    @_session_activity
    async def run_tests(self, request: RunTestsRequest) -> TestRunResult:
        """Roda o comando de testes do repo; o orquestrador não confia no relato do Claude.

        Grava o comando, a saída (cabeça + cauda) e o resumo da falha (PER-25); o log nunca muda
        o resultado."""
        sandbox = await self._connect(request.sandbox_id)
        command = request.target.test_command
        key = uuid.uuid4().hex
        writer: SessionLogWriter | None = None
        out: TestOutputLog | None = None
        started = time.monotonic()
        status = TestRunStatus.FAILED
        exit_code: int | None = None
        failing_count: int | None = None
        summary: str | None = None
        outcome: BaseException | None = None
        try:
            if self.settings.log_dir:
                # Sem `log_dir` o log fica desligado: nenhum arquivo e nenhuma linha em `test_runs`.
                try:
                    writer = SessionLogWriter(self.settings.log_dir, key, raw=False)
                    out = TestOutputLog(writer)
                    writer.write(LogEntry(LogLevel.RUN, command))
                except Exception:
                    activity.logger.warning("falha ao abrir o log dos testes", exc_info=True)
                if writer is not None:
                    await self._start_test_run(key, command, writer, request.round)
            try:
                result = await _run_with_heartbeat(
                    sandbox,
                    command,
                    TEST_COMMAND_TIMEOUT_S,
                    on_line=self._test_feed(out, "stdout"),
                    on_stderr=self._test_feed(out, "stderr"),
                )
            except CommandExitException as error:
                output = (error.stdout or "") + (error.stderr or "")
                # Assinatura sobre a saída inteira, com stdout e stderr em linhas separadas: o corte
                # do fim não muda os nomes, e uma linha `FAILED` do stderr continua no começo da linha.
                whole = f"{error.stdout or ''}\n{error.stderr or ''}"
                failed_tests = failed_test_names(whole)
                exit_code, failing_count = error.exit_code, len(failed_tests) or None
                summary = failure_summary(whole)
                return TestRunResult(
                    passed=False,
                    output=output[-TEST_OUTPUT_TAIL:],
                    failed_tests=failed_tests,
                    signature=failure_signature(whole),
                )
            except TimeoutException as error:
                # Timeout é vermelho, não falha: alimenta o loop de correção (teste travado/lento).
                status = TestRunStatus.TIMEOUT
                summary = f"timeout de {TEST_COMMAND_TIMEOUT_S // 60} min"
                return TestRunResult(
                    passed=False,
                    output=(
                        "o comando de testes estourou o timeout de"
                        f" {TEST_COMMAND_TIMEOUT_S // 60} min"
                        f" ({error}); algum teste travou ou ficou lento demais."
                    ),
                    # A mensagem traz o erro variável do E2B; a assinatura usa um texto fixo.
                    signature=failure_signature(TIMEOUT_SIGNATURE_TEXT),
                )
            status, exit_code = TestRunStatus.PASSED, 0
            output = (result.stdout or "") + (getattr(result, "stderr", "") or "")
            return TestRunResult(passed=True, output=output[-TEST_OUTPUT_TAIL:])
        except BaseException as exc:
            outcome = exc
            if isinstance(exc, asyncio.CancelledError):
                status = TestRunStatus.INTERRUPTED
            raise
        finally:
            if writer is not None:
                finish = self._finish_test_run(
                    writer, out, key, time.monotonic() - started,
                    status, exit_code, failing_count, summary,
                )  # fmt: skip
                # Cancelada de novo durante o fim: a exceção do comando (se houver) continua a que sobe.
                if await _finish_despite_cancel(finish) and outcome is None:
                    raise asyncio.CancelledError()

    @staticmethod
    def _test_feed(out: TestOutputLog | None, stream: str) -> Callable[[str], None] | None:
        if out is None:
            return None

        def feed(chunk: str) -> None:
            # Exceção aqui faria o E2B parar de ler a saída e falhar o comando.
            try:
                out.feed(stream, chunk)
            except Exception:
                activity.logger.warning("falha ao gravar o log dos testes", exc_info=True)

        return feed

    async def _start_test_run(
        self, key: str, command: str, writer: SessionLogWriter, round: int | None = None
    ) -> None:
        """Linha `running` em `test_runs`; nunca levanta."""
        if self.log_store is None:
            return
        try:
            start = TestRunStart(
                key=key,
                **_log_identity(activity.info()),
                command=redact_log(command),
                started_at=datetime.now(UTC).isoformat(),
                log_path=writer.log_path,
                round=round,
            )
            await asyncio.to_thread(self.log_store.start_test_run, start)
        except Exception:
            activity.logger.warning("falha ao gravar o início dos testes", exc_info=True)

    async def _finish_test_run(
        self,
        writer: SessionLogWriter,
        out: TestOutputLog | None,
        key: str,
        duration: float,
        status: TestRunStatus,
        exit_code: int | None,
        failing_count: int | None,
        summary: str | None,
    ) -> None:
        """Cauda da saída, linha de fim, gzip e status final em `test_runs`; nunca levanta."""

        def close() -> str | None:
            if out is not None:
                out.finish()
            writer.write(_test_end_line(status, duration, exit_code, failing_count))
            return writer.close()[0]

        log_path = writer.log_path
        try:
            log_path = await asyncio.to_thread(close)
        except Exception:
            activity.logger.warning("falha ao fechar o log dos testes", exc_info=True)
        if self.log_store is None:
            return
        try:
            end = TestRunEnd(
                key=key,
                finished_at=datetime.now(UTC).isoformat(),
                duration_s=duration,
                status=status,
                exit_code=exit_code,
                failing_count=failing_count,
                failure_summary=summary,
                log_path=log_path,
            )
            await asyncio.to_thread(self.log_store.finish_test_run, end)
        except Exception:
            activity.logger.warning("falha ao gravar o fim dos testes", exc_info=True)

    @activity.defn
    async def commit_implementation(self, request: CommitImplementationRequest) -> str:
        """Commita o que sobrou e empurra para factory/<ID>; devolve o HEAD local (igual ao
        `base_sha` = a sessão não mudou nada)."""
        sandbox = await self._connect(request.sandbox_id)
        message = request.message or f"feat: implementa {request.identifier}"
        return await self._commit_and_push(
            sandbox,
            request.identifier,
            request.target,
            request.base_sha,
            message,
            request.require_changes,
        )

    async def _commit_and_push(
        self,
        sandbox: Any,
        identifier: str,
        target: RepoTarget,
        base_sha: str,
        message: str,
        require_changes: bool,
    ) -> str:
        """Commita o que sobrou e empurra para factory/<ID> sem force; devolve o HEAD local."""
        branch = plan_branch(identifier)
        repo = target.repo
        token_env = await self._token_env(repo)
        url = self._authed_url(repo)

        async def git(cmd: str, **kwargs: Any) -> str:
            result = await sandbox.commands.run(
                cmd, cwd=REPO_DIR, timeout=GIT_COMMAND_TIMEOUT_S, **kwargs
            )
            return result.stdout.strip()

        await git("git add -A")
        # Merge em andamento (resolução de conflito) vira commit de merge (dois pais) mesmo sem
        # diferença contra o HEAD.
        await git(
            f"if git rev-parse -q --verify MERGE_HEAD >/dev/null || ! git diff --cached --quiet;"
            f' then {GIT_NO_HOOKS} commit -m "{message}"; fi'
        )
        local_sha = await git("git rev-parse HEAD")
        if local_sha == base_sha:
            if require_changes:
                raise ApplicationError("o agente não fez mudanças", non_retryable=True)
            return local_sha
        remote = await git(
            f"git ls-remote --heads {url} refs/heads/{branch}", envs=token_env
        )
        remote_sha = remote.split()[0] if remote else ""
        if remote_sha == local_sha:
            return local_sha  # retry depois de um push que já aconteceu
        if remote_sha != base_sha:
            raise ApplicationError(
                f"branch {branch} mudou no remoto desde o clone", non_retryable=True
            )
        await git(
            f"{GIT_NO_HOOKS} push {url} HEAD:refs/heads/{branch}", envs=token_env
        )
        return local_sha

    @activity.defn
    async def provider_availability(
        self, request: ProviderAvailabilityRequest
    ) -> ProviderAvailability:
        """Qual provedor está elegível depois de um limite (PER-41). O provedor que falhou conta
        como bloqueado pelo próprio erro, mesmo que o limite não tenha sido gravado."""
        failed = None
        if request.failed_provider is not None:
            now = datetime.now(UTC)
            try:
                reason = LimitReason(request.failed_reason)
            except ValueError:
                reason = LimitReason.UNKNOWN
            failed = ProviderLimit(
                request.failed_provider,
                reason,
                _plausible_reset(request.failed_resets_at, now),
                now,
            )
        choice = await asyncio.to_thread(self._choose, failed)
        return ProviderAvailability(
            choice.provider,
            choice.failover_from,
            choice.resets_at,
            choice.credit_retry,
            choice.blocked,
        )

    @activity.defn
    async def stop_session(self, request: StopSessionRequest) -> None:
        """Encerra o processo da IA de todos os provedores no sandbox (checkpoint de sessão
        interrompida). Falha se o sandbox não existe mais: o workflow então pula o commit."""
        sandbox = await self._connect(request.sandbox_id)
        if self._provider is not None:
            providers = [self._provider]
        else:
            assert self.registry is not None
            providers = []
            for name in order_providers(PROVIDERS):
                try:
                    providers.append(await asyncio.to_thread(self.registry.build, name))
                except ApplicationError:
                    continue  # sem credencial: não pode ter sessão rodando
        # A sessão pode ter rodado em qualquer provedor (failover): encerra todos.
        for provider in providers:
            try:
                await provider.stop_session(sandbox)
            except Exception:
                activity.logger.warning(
                    "falha ao encerrar a sessão de %s", provider.name, exc_info=True
                )

    @activity.defn
    async def kill_sandbox(self, sandbox_id: str) -> None:
        # kill retorna False se o sandbox já não existe — idempotente.
        await self.sandbox_cls.kill(sandbox_id, api_key=self.settings.e2b_api_key)
