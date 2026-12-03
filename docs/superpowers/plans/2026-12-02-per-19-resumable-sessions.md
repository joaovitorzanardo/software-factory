# PER-19: sessões retomáveis (queda e parada do worker) — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** uma sessão (implementação, correção, análise ou testes) interrompida por causa externa (queda do worker, ou parada planejada com SIGTERM) é salva num checkpoint `wip` e repetida num sandbox novo, sem falhar o workflow e sem contar tentativa.

**Architecture:** um módulo novo, `orchestration/interruptions.py`, tem o helper único `execute_session` (função de módulo, não método) que roda a activity de sessão e transforma o `ActivityError` de uma interrupção em `SessionInterruption`, segundo uma tabela de políticas (`INTERRUPTION_POLICIES`: detecção, espera, aviso, contador). No `SessionWorkflow`, cada corpo de sessão (`_implement_session`, `_analysis_session` e, na review, `_review_session`/`_review_fix_session`) roda dentro de `_with_interruptions`: numa interrupção, o corpo faz o checkpoint (`stop_session` + `commit_implementation` com `wip: <etapa> de <ID> (sessão interrompida)`) antes do `kill_sandbox`, e o loop repete o corpo depois da espera da política, perguntando no Linear depois de `MAX_INTERRUPTIONS` seguidas. Na parada planejada, o worker trata SIGTERM com `graceful_shutdown_timeout` e as activities de sessão fazem o checkpoint elas mesmas ao serem canceladas por shutdown, terminando com `ApplicationError(type="SessionInterrupted")`.

**Tech Stack:** Python 3.12, Temporal (`temporalio` 1.37), E2B, Docker Compose, `unittest` + `WorkflowEnvironment` (time-skipping).

**Spec:** issue PER-19 (Linear, https://linear.app/joao-vitor-zanardo/issue/PER-19). Consumidores seguintes: PER-20 (espera do reset do limite: novo motivo em `INTERRUPTION_POLICIES`, e `review_pull`/`implement_review_fix`/`generate_plan` passam a usar `execute_session`) e PER-35 (`--resume`).

## Global Constraints

- Constantes, valores exatos: `MAX_INTERRUPTIONS = 3` (interrupções **seguidas por sessão**; na 3ª, pergunta antes de repetir); `SESSION_INTERRUPTED = "SessionInterrupted"` (tipo do `ApplicationError`); `SESSION_HEARTBEAT_TIMEOUT = timedelta(minutes=2)` (o mesmo de hoje); `WORKER_GRACEFUL_SHUTDOWN = timedelta(seconds=20)`; `stop_grace_period: 90s` no serviço `worker` do compose.
- Mensagem do checkpoint: `wip: <etapa> de <ID> (sessão interrompida)`, com `<etapa>` = `implementação`, `correção (tentativa <n>)` ou `correção da review <n>` (no workflow) e `implementação` ou `correção` (dentro da activity, que não sabe a tentativa).
- Detecção da queda: `ActivityError` cuja `cause` é `temporalio.exceptions.TimeoutError` com `type == TimeoutType.HEARTBEAT`. `START_TO_CLOSE` **não** é interrupção (sessão lenta continua sendo falha).
- Política da queda e da parada (`SessionInterrupted`): espera zero, sem aviso no Linear, contador `"worker"` com limite `MAX_INTERRUPTIONS`. As duas compartilham o contador.
- Interrupções não contam para `MAX_FIX_ATTEMPTS` nem para `MAX_REVIEW_ROUNDS`. A resposta à pergunta de `MAX_INTERRUPTIONS` zera só o contador da política.
- Cancelamento (Canceled/Paused, `is_cancellation`) **nunca** vira interrupção: propaga como hoje.
- Checkpoint do workflow é de melhor esforço: falha vira `workflow.logger.warning`, nunca falha o workflow. Se `stop_session` falha (sandbox expirado ou inexistente), pula o commit.
- A sessão de análise não commita no checkpoint (o repo dela é descartável por desenho, ver `ANALYZE_ACCESS`); só encerra o processo da IA. **Desvio consciente da issue**, que lista `analyze_failure` entre as sessões com commit.
- Encerrar o processo da IA passa por `AIProvider.stop_session` (já existe no Claude e no Codex). Os prompts continuam neutros quanto ao provedor.
- Fora do escopo: `review_pull`, `implement_review_fix`, `resolve_conflicts` e `generate_plan` usando `execute_session` (PER-20); `--resume` da conversa (PER-35); mudança na reconciliação.
- Testes: `PYTHONPATH=src python3 -m unittest discover -s tests` (todos verdes ao fim de cada task).
- Branch: `feat/per-19-resumable-sessions`, a partir de `main` depois do merge da PER-40 (o código usa o `ProviderRegistry`). Commits em português, prefixo `feat:`/`fix:`/`docs:` e `(PER-19)` no fim do título.
- **Deploy:** muda a sequência do `ImplementIssueWorkflow` e do `ReviewIssueWorkflow` e registra uma activity nova. Drenar antes: nenhum `implement-issue-*` ou `review-issue-*` rodando (sem `workflow.patched`, como nas outras mudanças de sequência do projeto).

## Review Focus

1. **Cancelar ou pausar a issue durante uma sessão:** o `CancelledError` não pode ser classificado como interrupção nem disparar checkpoint ou repetição. Teste na Task 4 (`test_cancel_during_session_is_not_an_interruption`).
2. **Worker fora por mais de 55 min (sandbox expirado):** `stop_session` falha, o commit é pulado, a sessão repete a partir do último checkpoint empurrado e o workflow não falha. Teste na Task 4 (`test_dead_sandbox_skips_checkpoint_and_repeats`).
3. **Queda durante o `run_tests` depois de uma sessão que mudou arquivos:** o checkpoint guarda essas mudanças (commit `wip` sobre o `base_sha` do clone) antes do `kill_sandbox`. Teste na Task 4 (`test_tests_heartbeat_timeout_checkpoints_session_work`).
4. **Sessão repetida verde sem diff novo depois do checkpoint:** o `require_changes` do commit final é falso (o `base_sha` já não é o `_plan_sha`), e a PR abre. Teste na Task 4 (`test_repeat_after_checkpoint_green_without_new_diff_opens_pr`).
5. **Push do checkpoint rejeitado na parada planejada** (branch mudou no remoto, rede fora): a activity ainda termina com `SessionInterrupted`, não com uma falha genérica que viraria tentativa vermelha. Teste na Task 2 (`test_shutdown_checkpoint_push_failure_still_interrupts`).

---

## Estrutura de arquivos

| Arquivo | Mudança |
|---|---|
| `src/software_factory/orchestration/interruptions.py` | **novo**: `InterruptionPolicy`, `INTERRUPTION_POLICIES`, `SessionInterruption`, `classify`, `execute_session`, `session_interrupted_error`, constantes |
| `src/software_factory/orchestration/activities.py` | activity `stop_session`; `_commit_and_push` extraído de `commit_implementation`; checkpoint por shutdown em `implement_plan`/`implement_fix`/`analyze_failure`; `run_tests` com `SessionInterrupted`; `RESUME_NOTE` nos prompts |
| `src/software_factory/orchestration/models.py` | `StopSessionRequest` |
| `src/software_factory/orchestration/sessions.py` | `_with_interruptions`, `_checkpoint_interrupted`, `interruption_question`; `_implement_session`/`_analysis_session`/`_run_tests` via `execute_session`; parâmetro `state`; `None` = parou |
| `src/software_factory/orchestration/implement_workflow.py` | trata `None` de `_implement_session` |
| `src/software_factory/orchestration/review_workflow.py` | `_review_session` e `_review_fix_session` dentro de `_with_interruptions`; trata `None` |
| `src/software_factory/orchestration/worker.py` | `install_shutdown_handlers`, `graceful_shutdown_timeout`, registra `stop_session` |
| `docker-compose.yml` | `stop_grace_period: 90s` no `worker` |
| `CLAUDE.md`, `README.md` | loop de correção, "Falha de sessão alimenta o loop", estrutura, Docker |
| `tests/test_interruptions.py` | **novo** |
| `tests/test_activities.py`, `tests/test_implement_workflow.py`, `tests/test_review_workflow.py`, `tests/test_worker.py` (**novo**) | testes |

---

### Task 1: helper `execute_session` e políticas de interrupção

**Files:**
- Create: `src/software_factory/orchestration/interruptions.py`
- Test: `tests/test_interruptions.py`

**Interfaces:**
- Consumes: `is_cancellation` (`orchestration/cancellation.py`).
- Produces:
  - `SESSION_INTERRUPTED: str = "SessionInterrupted"`, `MAX_INTERRUPTIONS: int = 3`, `SESSION_HEARTBEAT_TIMEOUT: timedelta = timedelta(minutes=2)`.
  - `@dataclass(frozen=True) class InterruptionPolicy: name: str; label: str; detect: Callable[[ActivityError], bool]; wait: Callable[[ActivityError], timedelta] = lambda _: timedelta(0); notice: Callable[[ActivityError], str] | None = None; counter: str = "worker"; limit: int = MAX_INTERRUPTIONS`. `label` é o texto curto da causa nas mensagens (ex.: `"o worker caiu ou reiniciou"`).
  - `WORKER_DOWN: InterruptionPolicy` (name `"worker_down"`, detecta o heartbeat timeout) e `WORKER_SHUTDOWN: InterruptionPolicy` (name `"worker_shutdown"`, detecta `ApplicationError` com `type == SESSION_INTERRUPTED`, label `"o worker foi desligado"`).
  - `INTERRUPTION_POLICIES: tuple[InterruptionPolicy, ...] = (WORKER_DOWN, WORKER_SHUTDOWN)`.
  - `class SessionInterruption(ApplicationError)`: `__init__(self, policy: InterruptionPolicy, error: ActivityError)`, atributos `.policy` e `.error`, `non_retryable=True`. É `ApplicationError` (não `ActivityError`) para que os `except ActivityError` atuais não a engulam e, se escapar sem tratamento, falhe o workflow como hoje em vez de repetir a workflow task para sempre.
  - `classify(error: ActivityError, policies: Sequence[InterruptionPolicy] | None = None) -> InterruptionPolicy | None`: `None` em cancelamento; senão a primeira política cujo `detect` casa. `policies=None` lê `INTERRUPTION_POLICIES` **na hora da chamada** (os testes fazem patch do atributo do módulo).
  - `async def execute_session(activity: str, arg: Any, *, result_type: type[T], start_to_close_timeout: timedelta, heartbeat_timeout: timedelta | None = None) -> T`: `workflow.execute_activity` com `retry_policy=RetryPolicy(maximum_attempts=1)` e `heartbeat_timeout or SESSION_HEARTBEAT_TIMEOUT` (lido na hora da chamada); em `ActivityError`, `classify`; casou → `raise SessionInterruption(policy, error) from error`; senão re-levanta o `ActivityError`.
  - `session_interrupted_error() -> ApplicationError`: `ApplicationError("sessão interrompida: o worker está desligando", type=SESSION_INTERRUPTED, non_retryable=True)` (usado pelas activities na Task 2).

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_interruptions.py`, reaproveitando o padrão `activity_error(cause)` de `tests/test_sessions.py` (copie o helper ou importe de lá):

```python
def test_heartbeat_timeout_is_worker_down(self):
    cause = TimeoutError("timeout", type=TimeoutType.HEARTBEAT, last_heartbeat_details=[])
    self.assertIs(classify(activity_error(cause)), WORKER_DOWN)

def test_start_to_close_timeout_is_a_failure(self):
    cause = TimeoutError("timeout", type=TimeoutType.START_TO_CLOSE, last_heartbeat_details=[])
    self.assertIsNone(classify(activity_error(cause)))

def test_session_interrupted_is_worker_shutdown(self):
    self.assertIs(classify(activity_error(session_interrupted_error())), WORKER_SHUTDOWN)

def test_other_application_error_is_a_failure(self):
    self.assertIsNone(classify(activity_error(ApplicationError("claude falhou", non_retryable=True))))

def test_cancellation_is_never_an_interruption(self):
    always = InterruptionPolicy("any", "qualquer", detect=lambda e: True)
    self.assertIsNone(classify(activity_error(CancelledError("cancelado")), [always]))

def test_reads_module_policies_at_call_time(self):
    fake = InterruptionPolicy("fake", "falso", detect=lambda e: True)
    with mock.patch.object(interruptions, "INTERRUPTION_POLICIES", (fake,)):
        self.assertIs(classify(activity_error(ApplicationError("x"))), fake)

def test_worker_policies_share_the_counter(self):
    self.assertEqual(WORKER_DOWN.counter, WORKER_SHUTDOWN.counter)
    self.assertEqual((WORKER_DOWN.limit, WORKER_DOWN.wait(None)), (3, timedelta(0)))
    self.assertIsNone(WORKER_DOWN.notice)

def test_session_interruption_is_not_an_activity_error(self):
    error = SessionInterruption(WORKER_DOWN, activity_error(ApplicationError("x")))
    self.assertNotIsInstance(error, ActivityError)
    self.assertTrue(error.non_retryable)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_interruptions -v`
Expected: FAIL com `ModuleNotFoundError: No module named 'software_factory.orchestration.interruptions'`

- [ ] **Step 3: Implementar `interruptions.py`** com as interfaces acima. Docstring do módulo: o que é uma interrupção, e que um motivo novo (PER-20) é só uma `InterruptionPolicy` a mais na tupla, sem mudar os pontos de chamada.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_interruptions -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/interruptions.py tests/test_interruptions.py
git commit -m "feat: helper execute_session e políticas de interrupção de sessão (PER-19)"
```

---

### Task 2: activities — `stop_session` e checkpoint na parada do worker

**Files:**
- Modify: `src/software_factory/orchestration/models.py` (nova dataclass)
- Modify: `src/software_factory/orchestration/activities.py` (`commit_implementation` em ~741-783; `implement_plan`, `analyze_failure`, `implement_fix`, `run_tests`)
- Modify: `src/software_factory/orchestration/worker.py` (registrar `activities.stop_session`)
- Test: `tests/test_activities.py`

**Interfaces:**
- Consumes: `session_interrupted_error`, `SESSION_INTERRUPTED` (Task 1); `AIProvider.stop_session(sandbox)` (já existe).
- Produces:
  - `@dataclass(frozen=True) class StopSessionRequest: sandbox_id: str` em `models.py`.
  - `@activity.defn async def stop_session(self, request: StopSessionRequest) -> None` em `SandboxActivities`: conecta no sandbox (falha se ele não existe mais), resolve o provedor (`_session_provider`) e chama `provider.stop_session(sandbox)`.
  - `async def _commit_and_push(self, sandbox: Any, identifier: str, target: RepoTarget, base_sha: str, message: str, require_changes: bool) -> str`: o corpo atual de `commit_implementation` (add, commit com `MERGE_HEAD`, `ls-remote`, push sem force), sem o `_connect`. `commit_implementation` passa a só conectar e delegar; comportamento idêntico.
  - Dentro das sessões: `implement_plan` faz checkpoint com etapa `"implementação"`, `implement_fix` com `"correção"`, `analyze_failure` só encerra o processo (sem commit). Todas terminam com `session_interrupted_error()`.
  - `run_tests` cancelado por shutdown: levanta `session_interrupted_error()`, sem checkpoint.

Comportamento comum (um helper privado, ex.: `_run_session_or_checkpoint(provider, sandbox, prompt_path, access, timeout, identifier, target, stage: str | None)`): roda `_run_session`; em `asyncio.CancelledError` com `activity.is_worker_shutdown()` verdadeiro, chama `provider.stop_session(sandbox)` (exceção → warning), e se `stage` não é `None` lê o `base_sha` com `git rev-parse refs/remotes/origin/factory/<ID>` (o mesmo que o `clone_branch` devolveu) e chama `_commit_and_push(..., f"wip: {stage} de {identifier} (sessão interrompida)", require_changes=False)` (exceção → warning); por fim `raise session_interrupted_error()`. `CancelledError` sem shutdown re-levanta sem tocar em nada.

- [ ] **Step 1: Escrever os testes que falham** em `TestSandboxActivities`. Para bloquear a sessão, use `FakeCommands.hook` que espera um `asyncio.Event` que nunca é setado quando o comando contém `claude -p`; rode a activity numa task com `self.env.run(...)`, espere o comando aparecer em `runs`, e então `self.env.worker_shutdown()` seguido de `self.env.cancel(ActivityCancellationDetails(worker_shutdown=True))`. Respostas do fake: `"rev-parse refs/remotes/origin"` → `"sha-base"`, `"rev-parse HEAD"` → `"sha-new"`, `"ls-remote"` → `"sha-base\trefs/heads/factory/ENG-12"`.

```python
async def test_shutdown_during_implement_checkpoints_and_interrupts(self):
    error = await self.shutdown_during(self.activities.implement_plan, implement_request())
    self.assertEqual(error.type, "SessionInterrupted")
    cmds = [r["cmd"] for r in FakeSandbox.instance.commands.runs]
    self.assertTrue(any("pkill" in c for c in cmds))
    self.assertTrue(any('commit -m "wip: implementação de ENG-12 (sessão interrompida)"' in c for c in cmds))
    self.assertTrue(any(" push " in c for c in cmds))
    self.assertLess(index_of("pkill", cmds), index_of("git add -A", cmds))

async def test_shutdown_during_fix_uses_correcao_stage(self):
    # mensagem "wip: correção de ENG-12 (sessão interrompida)"

async def test_shutdown_during_analysis_stops_without_commit(self):
    # SessionInterrupted; pkill presente; nenhum "git add" nem "push"

async def test_shutdown_checkpoint_push_failure_still_interrupts(self):
    # fail={"push": ("", "rejected", 1)} → ainda SessionInterrupted

async def test_cancel_without_shutdown_propagates_without_checkpoint(self):
    # só env.cancel() (cancel_requested): CancelledError; nenhum pkill nem commit

async def test_shutdown_during_tests_interrupts_without_checkpoint(self):
    # run_tests bloqueado no test_command; SessionInterrupted; nenhum git

async def test_stop_session_stops_the_provider_process(self):
    await self.env.run(self.activities.stop_session, StopSessionRequest("sbx-1"))
    self.assertTrue(any("pkill" in r["cmd"] for r in FakeSandbox.instance.commands.runs))

async def test_commit_implementation_unchanged(self):
    # os testes atuais de commit_implementation continuam passando sem mudança
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_activities -v`
Expected: FAIL (`StopSessionRequest` não existe; sem checkpoint o cancelamento sai como `CancelledError`)

- [ ] **Step 3: Implementar** `StopSessionRequest`, `_commit_and_push`, `stop_session`, o helper de checkpoint, e usá-lo nas três sessões e no `run_tests`. Registrar `activities.stop_session` na lista do `Worker` em `worker.py`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_activities -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/models.py src/software_factory/orchestration/activities.py src/software_factory/orchestration/worker.py tests/test_activities.py
git commit -m "feat: checkpoint da sessão quando o worker desliga e activity stop_session (PER-19)"
```

---

### Task 3: prompts avisam sobre o trabalho parcial

**Files:**
- Modify: `src/software_factory/orchestration/activities.py` (`build_implement_prompt` ~131-148, `build_analyze_prompt` ~199-228, `build_fix_prompt` ~231-245)
- Test: `tests/test_activities.py` (`TestBuildImplementPrompt`, `TestFixPrompts`)

**Interfaces:**
- Produces: `RESUME_NOTE: str` em `activities.py`, usado nos três prompts (substitui o item atual "Pode haver trabalho parcial de uma tentativa anterior..." do prompt de implementação). Texto exato:

```python
RESUME_NOTE = (
    "A branch pode ter trabalho parcial de uma sessão interrompida (commits `wip: ...`). "
    "Antes de começar, confira `git log`, `git status` e o diff contra o plano, e continue "
    "de onde parou, sem refazer o que já está feito."
)
```

No prompt da análise, o diff é "contra o plano original" e o objetivo continua sendo achar a causa raiz (o item entra junto do parágrafo "O repositório está em ...").

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_implement_prompt_has_resume_note(self):
    self.assertIn(RESUME_NOTE, build_implement_prompt(ISSUE, "pytest"))

def test_fix_prompt_has_resume_note(self):
    self.assertIn(RESUME_NOTE, build_fix_prompt(fix_request(), "pytest"))

def test_analyze_prompt_mentions_wip_commits(self):
    self.assertIn("wip: ...", build_analyze_prompt(analyze_request(), "pytest"))
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_activities -k prompt -v`
Expected: FAIL com `ImportError: cannot import name 'RESUME_NOTE'`

- [ ] **Step 3: Adicionar `RESUME_NOTE` e usá-lo nos três prompts**

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_activities -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/activities.py tests/test_activities.py
git commit -m "feat: prompts das sessões retomam o trabalho parcial de uma sessão interrompida (PER-19)"
```

---

### Task 4: `SessionWorkflow` repete a sessão interrompida (implementação, correção, análise, testes)

**Files:**
- Modify: `src/software_factory/orchestration/sessions.py`
- Modify: `src/software_factory/orchestration/implement_workflow.py:676-680`
- Test: `tests/test_implement_workflow.py`

**Interfaces:**
- Consumes: `execute_session`, `SessionInterruption`, `InterruptionPolicy`, `MAX_INTERRUPTIONS` (Task 1); activity `stop_session` com `StopSessionRequest` (Task 2).
- Produces (em `SessionWorkflow`):
  - `async def _with_interruptions(self, issue: PlanIssueInput, state: str, stage: str, body: Callable[[], Awaitable[T]]) -> T | None`. `None` = a issue saiu de `state` durante a pergunta (parou).
  - `async def _checkpoint_interrupted(self, sandbox_id: str, issue: PlanIssueInput, base_sha: str, stage: str) -> None`: `stop_session` (`start_to_close_timeout=timedelta(seconds=90)`, `RetryPolicy(maximum_attempts=2)`); se falhar, warning e retorna sem commit; senão `self._commit(sandbox_id, issue, base_sha, f"wip: {stage} de {issue.identifier} (sessão interrompida)", require_changes=False)`, com `ActivityError` → warning. Cancelamento propaga (use `failure_message`, que re-levanta).
  - `_implement_session(self, issue, state: str, attempt: int, fix: FixAnalysis | None = None) -> SessionOutcome | None` e `_analysis_session(self, issue, state: str, test_output, attempts) -> FixAnalysis | str | None`: o corpo atual vira `_implement_session_once`/`_analysis_session_once`, chamado por `_with_interruptions`.
  - `_run_tests` passa a usar `execute_session("run_tests", ..., start_to_close_timeout=timedelta(minutes=12))`.
  - `interruption_question(stage: str, policy: InterruptionPolicy, n: int, state: str) -> str` (função de módulo) e o rótulo curto `f"Sessão de {stage} interrompida {n} vezes seguidas"` nas clarificações.

Algoritmo de `_with_interruptions` (o resto os testes determinam):

```python
counts: dict[str, int] = {}
while True:
    try:
        return await body()
    except SessionInterruption as interruption:
        policy = interruption.policy
        counts[policy.counter] = counts.get(policy.counter, 0) + 1
        workflow.logger.warning("%s: sessão de %s interrompida (%s)", issue.identifier, stage, policy.name)
        if policy.notice is not None:
            # post_comment, id workflow.uuid4(), como em _ask, sem esperar resposta
            ...
        wait = policy.wait(interruption.error)
        if wait > timedelta(0):
            await workflow.sleep(wait)
        if counts[policy.counter] >= policy.limit:
            question = interruption_question(stage, policy, counts[policy.counter], state)
            label = f"Sessão de {stage} interrompida {counts[policy.counter]} vezes seguidas"
            if not await self._ask(issue, question, state, label=label):
                return None
            counts[policy.counter] = 0
```

Dentro de `_implement_session_once`: as chamadas de `implement_plan`, `implement_fix` e `_run_tests` passam a `execute_session`; um `except SessionInterruption: await self._checkpoint_interrupted(sandbox_id, issue, base_sha, stage); raise` envolve sessão + testes (antes do `finally: kill_sandbox`). O `except ActivityError` atual do `implement_fix` continua igual (não pega `SessionInterruption`). `_analysis_session_once` não faz checkpoint (só o `kill_sandbox` do `finally`).

Chamadores: `ImplementIssueWorkflow.run` passa `STATE_IN_PROGRESS` e, com `None`, publica os tokens e devolve `OUTCOME_STOPPED`; `_fix_until_green` passa o `state` dele e devolve `None` quando qualquer das três chamadas devolve `None`.

`interruption_question` diz: a sessão de `<stage>` foi interrompida `<n>` vezes seguidas porque `<policy.label>`; o trabalho de cada interrupção ficou em checkpoints `wip` em `factory/<ID>` quando o sandbox ainda existia; responda nesta thread para eu repetir a sessão, ou mova a issue para fora de `<state>` para parar.

- [ ] **Step 1: Estender o `FakeActivities`** de `tests/test_implement_workflow.py`: activity `stop_session` (registra `"stop_session"` em `calls`; com `dead_sandbox=True` levanta `ApplicationError("sandbox não encontrado", non_retryable=True)`); contadores `hang_implement_times`, `hang_fix_times`, `hang_analysis_times`, `hang_tests_times` (a execução fica `HANG_S = 3` segundos em `asyncio.sleep` **sem heartbeat** e depois devolve normalmente); `shutdown_implement_times` (levanta `session_interrupted_error()`). Registrar `fake.stop_session` em `activities(fake)`. No `run_workflow`, `mock.patch.object(interruptions, "SESSION_HEARTBEAT_TIMEOUT", timedelta(seconds=1))` enquanto o worker roda.

- [ ] **Step 2: Escrever os testes que falham**

```python
async def test_implement_heartbeat_timeout_repeats_session(self):
    fake = FakeActivities(hang_implement_times=1)
    result = await self.run_workflow(fake)
    self.assertEqual(result.outcome, "pr_opened")
    self.assertEqual(fake.calls.count("implement_plan"), 2)
    self.assertEqual(fake.commits[0].message, "wip: implementação de ENG-12 (sessão interrompida)")
    self.assertFalse(fake.commits[0].require_changes)
    self.assertEqual(fake.calls.count("create_sandbox"), fake.calls.count("kill_sandbox"))
    self.assertLess(fake.calls.index("stop_session"), fake.calls.index("commit_implementation"))

async def test_fix_heartbeat_timeout_does_not_count_attempt(self):
    fake = FakeActivities(red_runs=1, hang_fix_times=1)
    result = await self.run_workflow(fake)
    self.assertEqual(result.outcome, "pr_opened")
    self.assertEqual(fake.calls.count("implement_fix"), 2)
    self.assertEqual(fake.calls.count("analyze_failure"), 1)
    self.assertIn("wip: correção (tentativa 1) de ENG-12 (sessão interrompida)", [c.message for c in fake.commits])

async def test_analysis_heartbeat_timeout_repeats_without_checkpoint(self):
    fake = FakeActivities(red_runs=1, hang_analysis_times=1)
    result = await self.run_workflow(fake)
    self.assertEqual(fake.calls.count("analyze_failure"), 2)
    self.assertEqual(fake.analyze_requests[1].attempts, ())
    self.assertNotIn("stop_session", fake.calls)

async def test_tests_heartbeat_timeout_checkpoints_session_work(self):
    fake = FakeActivities(hang_tests_times=1)
    result = await self.run_workflow(fake)
    self.assertEqual(result.outcome, "pr_opened")
    self.assertEqual(fake.calls.count("implement_plan"), 2)
    self.assertEqual(fake.commits[0].base_sha, "sha-1")
    self.assertIn("sessão interrompida", fake.commits[0].message)

async def test_worker_shutdown_error_repeats_session(self):
    fake = FakeActivities(shutdown_implement_times=1)
    # pr_opened, 2× implement_plan, nenhuma pergunta

async def test_asks_after_max_interruptions_and_answer_resets(self):
    fake = FakeActivities(hang_implement_times=3, answers=["tente de novo"])
    result = await self.run_workflow(fake)
    self.assertEqual(result.outcome, "pr_opened")
    self.assertEqual(len(fake.comments), 1)
    self.assertIn("interrompida 3 vezes", fake.comments[0].body)
    self.assertEqual(fake.calls.count("implement_plan"), 4)

async def test_interruption_counter_is_per_session(self):
    fake = FakeActivities(red_runs=1, hang_implement_times=2, hang_fix_times=2)
    # pr_opened, nenhuma pergunta

async def test_stops_when_issue_leaves_during_interruption_question(self):
    fake = FakeActivities(hang_implement_times=3, stop_after_checks=0)
    # outcome "stopped", nenhum open_pull_request

async def test_dead_sandbox_skips_checkpoint_and_repeats(self):
    fake = FakeActivities(hang_implement_times=1, dead_sandbox=True)
    # pr_opened; nenhum commit com "sessão interrompida"; stop_session chamado

async def test_repeat_after_checkpoint_green_without_new_diff_opens_pr(self):
    fake = FakeActivities(hang_tests_times=1, unchanged_commits={2})
    # pr_opened; fake.commits[1].require_changes é False

async def test_cancel_during_session_is_not_an_interruption(self):
    # como test_cancel_during_session_kills_sandbox; além disso, nenhum stop_session e 1× implement_plan

async def test_new_interruption_reason_with_wait_needs_no_call_site_change(self):
    fake_policy = InterruptionPolicy(
        "fake_limit", "a conta bateu o limite",
        detect=lambda e: isinstance(e.cause, ApplicationError) and e.cause.type == "FakeLimit",
        wait=lambda e: timedelta(hours=5),
        notice=lambda e: "Esperando o reset do limite.",
        counter="fake_limit", limit=10,
    )
    # patch de interruptions.INTERRUPTION_POLICIES = (*INTERRUPTION_POLICIES, fake_policy);
    # implement_plan levanta ApplicationError("limite", type="FakeLimit", non_retryable=True) na 1ª vez
    # e grava activity.info().scheduled_time de cada execução
    self.assertEqual(result.outcome, "pr_opened")
    self.assertGreaterEqual(fake.implement_times[1] - fake.implement_times[0], timedelta(hours=5))
    self.assertIn("Esperando o reset do limite.", fake.comments[0].body)
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_implement_workflow -v`
Expected: os testes novos FAIL (heartbeat timeout falha o workflow / vira tentativa); os antigos seguem PASS

- [ ] **Step 4: Implementar** `_with_interruptions`, `_checkpoint_interrupted`, `interruption_question`, a divisão `_implement_session`/`_implement_session_once` e `_analysis_session`/`_analysis_session_once`, `_run_tests` via `execute_session`, o parâmetro `state` e o tratamento de `None` em `_fix_until_green` e em `ImplementIssueWorkflow.run`. Importar `interruptions` dentro do `workflow.unsafe.imports_passed_through()` de `sessions.py` (o patch dos testes depende disso). Atualizar a docstring de `_implement_session` e `_analysis_session`.

- [ ] **Step 5: Rodar a suíte inteira e ver passar**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS (o `test_review_workflow` ainda passa: a Task 5 trata da review; se o fake da review precisar de `stop_session` para importar, adicione-o já aqui)

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/sessions.py src/software_factory/orchestration/implement_workflow.py tests/test_implement_workflow.py
git commit -m "feat: implement repete a sessão interrompida pela queda do worker, com checkpoint wip (PER-19)"
```

---

### Task 5: review — testes do head e correção da review protegidos

**Files:**
- Modify: `src/software_factory/orchestration/review_workflow.py` (`_review_session` ~394-424, `_review_fix_session` ~426-480 e os chamadores no loop ~216-290)
- Test: `tests/test_review_workflow.py`

**Interfaces:**
- Consumes: `_with_interruptions`, `_checkpoint_interrupted` (Task 4); `_run_tests` que já levanta `SessionInterruption` (Task 4).
- Produces: `_review_session(...) -> tuple[ReviewReport, str] | str | TestRunResult | None` e `_review_fix_session(...) -> SessionOutcome | None`, ambos via `_with_interruptions(issue, STATE_IN_REVIEW, stage, ...)`; `None` → `return await self._stopped(issue, follow_ups)`. `_review_session_once` não faz checkpoint (a review é só leitura); `_review_fix_session_once` faz `_checkpoint_interrupted(sandbox_id, issue, base_sha, f"correção da review {round}")` quando o `run_tests` depois da correção é interrompido. `review_pull` e `implement_review_fix` continuam com `workflow.execute_activity` direto (PER-20).

Sem esta task, o `SessionInterruption` levantado pelo `_run_tests` dentro da review falharia o workflow (o comportamento de hoje), não pior; com ela, a review também ganha a proteção nos testes e no `_fix_until_green`, que já vem da Task 4.

- [ ] **Step 1: Estender o fake da review** com `stop_session` e `hang_tests_times` (mesmo padrão da Task 4) e o patch de `SESSION_HEARTBEAT_TIMEOUT` no runner.

- [ ] **Step 2: Escrever os testes que falham**

```python
async def test_tests_heartbeat_timeout_before_review_repeats_round_without_counting(self):
    fake = FakeReviewActivities(hang_tests_times=1)
    result = await self.run_workflow(fake)
    self.assertEqual(result.outcome, "merged")
    self.assertEqual(fake.calls.count("review_pull"), 1)
    self.assertNotIn("stop_session", fake.calls)   # sem checkpoint na review só leitura

async def test_tests_heartbeat_timeout_after_review_fix_checkpoints(self):
    # 1ª review com achado fix; o run_tests depois do implement_review_fix trava 1×;
    # commit "wip: correção da review 1 de ENG-12 (sessão interrompida)"; merge no fim

async def test_fix_loop_inside_review_survives_heartbeat_timeout(self):
    # head vermelho → _fix_until_green → implement_fix trava 1× → verde → review → merge
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_review_workflow -v`
Expected: os testes novos FAIL (o workflow falha com `SessionInterruption`)

- [ ] **Step 4: Implementar** os wrappers e o tratamento de `None` no loop da review.

- [ ] **Step 5: Rodar a suíte inteira e ver passar**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/review_workflow.py tests/test_review_workflow.py
git commit -m "feat: review repete os testes e a correção interrompidos pela queda do worker (PER-19)"
```

---

### Task 6: worker trata SIGTERM; compose e documentação

**Files:**
- Modify: `src/software_factory/orchestration/worker.py`
- Modify: `docker-compose.yml` (serviço `worker`)
- Modify: `CLAUDE.md`, `README.md`
- Test: `tests/test_worker.py` (novo)

**Interfaces:**
- Produces: `WORKER_GRACEFUL_SHUTDOWN = timedelta(seconds=20)`; `def install_shutdown_handlers(worker: Any, loop: asyncio.AbstractEventLoop) -> None`: registra SIGTERM e SIGINT com `loop.add_signal_handler`; o callback agenda `worker.shutdown()` uma vez só (segundo sinal não agenda de novo) e guarda a referência da task. `run_worker` cria o `Worker` com `graceful_shutdown_timeout=WORKER_GRACEFUL_SHUTDOWN`, chama `install_shutdown_handlers(worker, asyncio.get_running_loop())` e loga `"desligando o worker: sessões em andamento fazem checkpoint"` no sinal.

Orçamento: 20 s de graça para activities curtas terminarem, depois o SDK cancela as sessões, que encerram a IA e fazem commit e push dentro dos 90 s do `stop_grace_period`.

- [ ] **Step 1: Escrever os testes que falham**

```python
class FakeLoop:
    def __init__(self): self.handlers = {}
    def add_signal_handler(self, sig, callback): self.handlers[sig] = callback

class FakeWorker:
    def __init__(self): self.shutdowns = 0
    async def shutdown(self): self.shutdowns += 1

async def test_sigterm_and_sigint_shut_down_the_worker_once(self):
    loop, worker = FakeLoop(), FakeWorker()
    install_shutdown_handlers(worker, loop)
    self.assertEqual(set(loop.handlers), {signal.SIGTERM, signal.SIGINT})
    loop.handlers[signal.SIGTERM]()
    loop.handlers[signal.SIGINT]()
    await asyncio.sleep(0)
    self.assertEqual(worker.shutdowns, 1)

def test_graceful_shutdown_fits_in_compose_grace_period(self):
    # Regex, não PyYAML: o PyYAML só chega como dependência transitiva.
    worker = Path("docker-compose.yml").read_text().split("\n  worker:\n", 1)[1].split("\n  api:\n", 1)[0]
    self.assertRegex(worker, r"\n    stop_grace_period: 90s\n")
    self.assertLess(WORKER_GRACEFUL_SHUTDOWN, timedelta(seconds=90))
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_worker -v`
Expected: FAIL com `ImportError: cannot import name 'install_shutdown_handlers'`

- [ ] **Step 3: Implementar** no `worker.py`; adicionar `stop_grace_period: 90s` ao serviço `worker` do `docker-compose.yml`, com um comentário de uma linha (cabe o checkpoint das sessões; o `depends_on: temporal` faz o `down` parar o worker antes do Temporal).

- [ ] **Step 4: Rodar a suíte inteira e ver passar**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Atualizar a documentação**
  - `CLAUDE.md`: em "Estrutura", `interruptions.py` (uma linha) e `stop_session` na lista do `activities.py`; nas seções "Loop de correção" e "Falha de sessão alimenta o loop", um parágrafo **Sessão interrompida (PER-19)** com: detecção (heartbeat timeout; `SessionInterrupted` da parada planejada), checkpoint `wip: <etapa> de <ID> (sessão interrompida)` de melhor esforço (análise sem commit), repetição num sandbox novo sem contar `MAX_FIX_ATTEMPTS`/`MAX_REVIEW_ROUNDS`, `MAX_INTERRUPTIONS = 3` seguidas por sessão → pergunta; SIGTERM com `graceful_shutdown_timeout` de 20 s e `stop_grace_period: 90s`; desligar sem parar os containers cai no heartbeat timeout; `review_pull`/`implement_review_fix`/`generate_plan`/`resolve_conflicts` ainda não usam o helper (PER-20); deploy só sem `implement-issue-*`/`review-issue-*` rodando. Na seção do `ImplementIssueWorkflow`, trocar "Falha da sessão inicial (`implement_plan`) falha o workflow" por "falha (não interrupção) da sessão inicial...".
  - `README.md`: no "Loop de correção" e na seção "Docker", o mesmo em duas ou três frases (parar com `docker compose down`/`stop` salva o trabalho; a sessão retoma ao subir).

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/worker.py docker-compose.yml tests/test_worker.py CLAUDE.md README.md
git commit -m "feat: worker desliga com graça no SIGTERM e documentação das sessões retomáveis (PER-19)"
```

---

### Task 7: verificação manual (critérios de aceite que só o ambiente real prova)

Sem código. Rodar com `docker compose up --build` e um repo de teste com `.factory.toml`. Registrar o resultado de cada item no PR.

- [ ] **Step 1: Parada planejada.** Mova uma issue planejada para `In Progress`; quando o `implement_plan` estiver rodando há alguns minutos, `docker compose down`. Esperado: o log do worker mostra o desligamento; `factory/<ID>` ganha `wip: implementação de <ID> (sessão interrompida)`. `docker compose up`: o histórico do workflow mostra `implement_plan` falhando com `SessionInterrupted`, um `implement_plan` novo começa sem pergunta no Linear e sem tentativa contada, e a PR abre quando os testes ficam verdes.
- [ ] **Step 2: Queda sem checkpoint.** Durante um `implement_fix`, `docker compose kill worker`; suba de novo em 5 min. Esperado: `TimeoutType.HEARTBEAT` no histórico, `stop_session` + commit `wip: correção (tentativa <n>) de <ID> (sessão interrompida)`, sessão repetida, sem nova análise.
- [ ] **Step 3: Parada longa.** Pare tudo (`docker compose stop`) no meio de uma sessão, espere mais de 35 min e suba. Esperado no histórico: `TimeoutType.HEARTBEAT`, **não** `START_TO_CLOSE`. Se aparecer `START_TO_CLOSE`, a detecção precisa cobrir esse caso: pare e reporte antes de fazer o merge.
- [ ] **Step 4: Rodar a suíte inteira uma última vez**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS
