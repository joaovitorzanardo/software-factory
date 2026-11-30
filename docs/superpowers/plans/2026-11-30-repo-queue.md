# Uma issue por repo (PER-16): Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cada repo alvo tem no máximo uma issue no fluxo da fábrica (do planejamento ao `Done`). As outras issues do mesmo repo esperam em `To Do`, numa fila FIFO, e são planejadas sozinhas quando o repo libera.

**Architecture:** A trava é o próprio status do Linear: o repo está **ocupado** se existe uma issue com
label de gatilho, resolvida para esse repo, em `In Planning`, `In Progress` ou `In Review`. O
`PlanIssueWorkflow`, depois de `resolve_target`, troca o seu `move_issue` para `In Planning` por um
child workflow `ClaimRepoWorkflow` com id `claim-repo-<repo em minúsculas>`. O Temporal garante um
só rodando por id, então a decisão "checar quem ocupa o repo e mover para `In Planning`" fica
serializada por repo. Repo ocupado: comentário "na fila" (id determinístico) e fim, sem mover. A
fila avança quando uma issue com label sai dos status que ocupam o repo (webhook →
`AdvanceRepoQueueWorkflow`) e, também, no fim da reconciliação do startup. Nos dois casos o repo
livre recebe o planejamento da issue em `To Do` mais antiga da fila.

**Tech Stack:** Python 3.12, Temporal (`temporalio`), FastAPI, Linear GraphQL via `httpx`, `unittest`.

**Spec:** issue PER-16 (https://linear.app/joao-vitor-zanardo/issue/PER-16) e a decisão da conversa
de 2026-11-30: o fluxo inteiro, do planejamento ao `Done`, roda uma issue por repo; só a fábrica
altera o repo, então a branch `factory/<ID>` criada no planejamento já parte do main atualizado.
Base: o PER-14 (branch `feat/story-dependencies`) precisa estar mergeado antes ou ser a base desta branch.

## Global Constraints

- A chave da trava é o **repo** (`owner/name`, comparado em minúsculas), não o projeto do Linear. O repo de uma issue segue a mesma regra de `resolve_repo`: um pin `tree/factory/` vence; senão, o único repo dos links do projeto. Para a fila, uma issue sem repo resolvível é ignorada (não ocupa nem entra na fila).
- Status que ocupam o repo: `HOLDING_STATES = (STATE_IN_PLANNING, STATE_IN_PROGRESS, STATE_IN_REVIEW)`, comparados por nome sem diferenciar maiúsculas. Só contam issues **com label de gatilho**.
- A checagem de bloqueadores (PER-14) continua sendo o primeiro passo. Issue bloqueada não toma a vez do repo e não entra na fila.
- Ordem da fila: menor `triggered_at` (o `trigger_time` de `KIND_PLAN` que a reconciliação já calcula). Empate: `identifier`.
- Id do comentário de fila: UUID v4-format de `sha256("queued:" + issue_id)`, publicado com `upsert_comment`.
- Ids: `claim-repo-<repo.lower()>` (child), `advance-repo-queue-<issue.id>` (webhook; rodando → `{"status": "duplicate"}`).
- Claim ocupado por outro run (`WorkflowAlreadyStartedError`): tenta de novo a cada `CLAIM_RETRY_DELAY = 5s`, até `CLAIM_ATTEMPTS = 24` vezes; esgotou → `ApplicationError(non_retryable=True)`.
- Query da fila: `QUEUE_PAGE_SIZE = 25`, `attachments(first: 20)`, `project { externalLinks(first: 10) }` (limite de complexidade do Linear).
- Mudança na sequência do `PlanIssueWorkflow` e no `PlanResult`: deploy sem nenhum `plan-issue-*` rodando.
- Testes: `PYTHONPATH=src python3 -m unittest discover -s tests`.

## Review Focus

- **Corrida:** duas issues do mesmo repo entram em `To Do` no mesmo segundo. Só uma pode ir para `In Planning`. O teste `test_second_claim_waits_for_first` (Task 4) cobre isso: a segunda espera o claim da primeira terminar e sai como `queued`.
- **Issue travada segura o repo:** workflow que falhou deixa a issue em `In Progress` sem compensação, e a fila para. O comentário de fila precisa nomear quem ocupa o repo e dizer como liberar. Coberto por `test_render_queued_comment_names_holder_and_how_to_free` (Task 1).
- **A própria issue não ocupa o repo dela mesma:** label adicionada com a issue já em `In Progress` (planejamento sem mover) não pode se ver como ocupante. Coberto por `test_holders_exclude_the_issue_itself` (Task 1).
- **Issue sem repo resolvível na varredura** (sem projeto, dois pins) não derruba a fila dos outros repos. Coberto por `test_unresolvable_issue_is_ignored` (Task 1).
- **Concluída sem label** (bloqueador qualquer) continua só desbloqueando; com label, desbloqueia **e** avança a fila. Coberto por `test_completed_with_label_starts_unblock_and_advance` (Task 5).

---

## File Structure

- Modify `src/software_factory/orchestration/repos.py`: `pick_repo` (regra pura extraída de `RepoActivities._pick_repo`).
- Modify `src/software_factory/orchestration/repo_activities.py`: `_pick_repo` passa a usar `pick_repo`.
- Create `src/software_factory/orchestration/repo_queue.py`: regras puras da fila (`issue_repo`, `repo_holders`, `next_queued`, `queued_comment_id`, `render_queued_comment`, `HOLDING_STATES`).
- Modify `src/software_factory/orchestration/models.py`: `ClaimRepoInput`, `ClaimResult`, `RepoQueueRequest`, `AdvanceResult`; `PlanResult.queued_behind`.
- Create `src/software_factory/orchestration/queue_activities.py`: `QueueActivities(linear, temporal, task_queue, trigger_labels)` com `list_repo_holders`, `list_queue_heads`, `issue_repo_of`, `start_plan_workflow`.
- Create `src/software_factory/orchestration/queue_workflow.py`: `ClaimRepoWorkflow`, `AdvanceRepoQueueWorkflow`, helper `advance_queue`.
- Modify `src/software_factory/orchestration/workflow.py`: o claim substitui o `move_issue` para `In Planning`.
- Modify `src/software_factory/orchestration/reconcile_workflow.py`: avança a fila de todos os repos no fim.
- Modify `src/software_factory/linear/events.py`, `linear/webhook.py`, `orchestration/dispatch.py`: gatilho `should_release` e `start_advance_workflow`.
- Modify `src/software_factory/config.py`, `orchestration/worker.py`: `FactorySettings.trigger_labels`, registro.
- Modify `CLAUDE.md`, `README.md`.

---

### Task 1: Regras puras da fila

**Files:**
- Modify: `src/software_factory/orchestration/repos.py`, `src/software_factory/orchestration/repo_activities.py`
- Create: `src/software_factory/orchestration/repo_queue.py`
- Test: `tests/test_repos.py`, `tests/test_repo_queue.py`

**Interfaces:**
- Consumes: `pinned_repos`, `linked_repos` (`repos.py`); `pending_issue` (`reconcile.py`); `unfinished_blockers` (`dependencies.py`); `Blocker`, `PendingIssue`, `STATE_*` (`models.py`).
- Produces:
  - `pick_repo(attachment_urls: Iterable[str], project: dict | None) -> tuple[str | None, str]` em `repos.py`: `(repo, "")` ou `(None, problema)`, com os mesmos textos de problema de hoje. `project` é `{"name": ..., "externalLinks": {"nodes": [{"url": ...}]}}` ou `None`.
  - Em `repo_queue.py`:
    - `HOLDING_STATES: tuple[str, ...]`
    - `issue_repo(node: dict) -> str | None`: `pick_repo` sobre `node["attachments"]["nodes"][*]["url"]` e `node["project"]`.
    - `repo_holders(nodes: list[dict], repo: str, trigger_labels: Iterable[str], exclude_issue_id: str) -> list[Blocker]`
    - `next_queued(nodes: list[dict], trigger_labels: Iterable[str], repo: str | None) -> list[PendingIssue]`: para cada repo livre (ou só `repo`, quando dado), a cabeça da fila. Candidata = `pending_issue(node).kind == KIND_PLAN`, sem `unfinished_blockers`, com `issue_repo` não nulo.
    - `queued_comment_id(issue_id: str) -> str`
    - `render_queued_comment(repo: str, holders: list[Blocker]) -> str`

- [ ] **Step 1: Testes de `pick_repo` em `tests/test_repos.py`**

`test_pick_repo_pin_wins_over_project`, `test_pick_repo_two_pins_is_problem`, `test_pick_repo_without_project_is_problem`, `test_pick_repo_project_without_repo_link_is_problem`, `test_pick_repo_project_with_two_repos_is_problem`, `test_pick_repo_single_project_repo`. Cada problema testa `repo is None` e um trecho do texto atual (ex.: `"não está em nenhum projeto"`).

- [ ] **Step 2: Testes de `repo_queue` em `tests/test_repo_queue.py`**

Helper `node(id, state, labels=("Feature",), repo="acme/app", pin=None, created="2026-11-30T10:00:00.000Z", blockers=())`, que monta o node no formato de `ISSUE_NODE_FIELDS` + `attachments` + `project`.

```python
def test_holders_in_holding_states_same_repo(self):
    nodes = [node("a", "In Progress"), node("b", "In Review", repo="acme/other"),
             node("c", "To Do"), node("d", "in planning", repo="ACME/App")]
    holders = repo_holders(nodes, "acme/app", ("feature",), exclude_issue_id="x")
    self.assertEqual([h.identifier for h in holders], ["A", "D"])

def test_holders_require_trigger_label(self): ...      # In Progress sem label → []
def test_holders_exclude_the_issue_itself(self): ...   # exclude_issue_id="a" → []
def test_pin_overrides_project_repo(self): ...         # pin acme/other, projeto acme/app → ocupa acme/other
def test_unresolvable_issue_is_ignored(self): ...      # sem projeto: nem holder nem candidata, e não levanta

def test_next_queued_picks_oldest_per_free_repo(self):
    nodes = [node("a", "To Do", created="2026-11-30T12:00:00.000Z"),
             node("b", "To Do", created="2026-11-30T11:00:00.000Z"),
             node("c", "To Do", repo="acme/busy"), node("d", "In Progress", repo="acme/busy")]
    heads = next_queued(nodes, ("feature",), repo=None)
    self.assertEqual([p.issue.issue_id for p in heads], ["b"])

def test_next_queued_filters_by_repo(self): ...          # repo="acme/other" → só a cabeça desse repo
def test_next_queued_skips_blocked(self): ...            # a mais antiga tem bloqueador aberto → a seguinte
def test_next_queued_ties_by_identifier(self): ...
def test_queued_comment_id_is_stable_uuid4(self): ...    # igual para o mesmo id, version == 4, difere de blocked_comment_id

def test_render_queued_comment_names_holder_and_how_to_free(self):
    text = render_queued_comment("acme/app", [Blocker("PER-1", "Login", "In Progress", "https://l/1")])
    self.assertIn("acme/app", text)
    self.assertIn("[PER-1](https://l/1)", text)
    self.assertIn("mova", text)  # como liberar um ocupante travado
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_repos tests.test_repo_queue -v`
Expected: FAIL (`ImportError: pick_repo` / `No module named ...repo_queue`)

- [ ] **Step 4: Implementar `pick_repo` e refatorar `RepoActivities._pick_repo` para usá-lo (mantém o retorno `str | RepoResolution`); implementar `repo_queue.py`**

`repo_holders` monta `Blocker(identifier, title, state.name, url)`. `next_queued` agrupa as candidatas por `repo.lower()`, descarta os repos com holder (`repo_holders` com `exclude_issue_id=""`) e ordena por `(datetime.fromisoformat(triggered_at), identifier)`. Texto fixo do comentário:

```
**software-factory está na fila do repo {repo}.**

A fábrica trabalha numa issue por repo, do planejamento ao Done. O repo está com:

- [PER-1](url) Título — In Progress

O planejamento desta issue começa sozinho quando o repo liberar (a issue acima chegar em Done ou sair de In Planning, In Progress e In Review). Se ela travou (o workflow falhou), mova-a para fora desses status para liberar o repo.
```

- [ ] **Step 5: Rodar a suíte inteira**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS (inclusive `tests/test_repo_activities.py`, que não muda)

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/repos.py src/software_factory/orchestration/repo_activities.py src/software_factory/orchestration/repo_queue.py tests/test_repos.py tests/test_repo_queue.py
git commit -m "feat: regras puras da fila de issues por repo"
```

---

### Task 2: Modelos e `QueueActivities`

**Files:**
- Modify: `src/software_factory/orchestration/models.py`, `src/software_factory/config.py`
- Create: `src/software_factory/orchestration/queue_activities.py`
- Test: `tests/test_queue_activities.py`

**Interfaces:**
- Consumes: Task 1; `ISSUE_NODE_FIELDS` (`reconcile_activities.py`); `start_issue_workflow`, `KIND_PLAN` (`dispatch.py`); `LinearClient.execute`.
- Produces (models.py, `@dataclass(frozen=True)`):
  - `ClaimRepoInput(issue: PlanIssueInput, repo: str)`
  - `ClaimResult(claimed: bool, moved: bool = False, holders: tuple[Blocker, ...] = ())`
  - `RepoQueueRequest(repo: str | None = None, exclude_issue_id: str = "")`
  - `AdvanceResult(started: list[str], skipped: int)`
  - `PlanResult.queued_behind: tuple[str, ...] = ()` (identifiers dos ocupantes)
- Produces (`QueueActivities`, `@activity.defn`):
  - `list_repo_holders(request: RepoQueueRequest) -> list[Blocker]` (exige `repo`)
  - `list_queue_heads(request: RepoQueueRequest) -> list[PendingIssue]`
  - `issue_repo_of(issue_id: str) -> str | None`
  - `start_plan_workflow(issue: PlanIssueInput) -> bool` (`start_issue_workflow(..., KIND_PLAN, issue, "fila do repo")`)
- `FactorySettings.trigger_labels: frozenset[str] = DEFAULT_TRIGGER_LABELS` (igual a `Settings`).

- [ ] **Step 1: Testes com `FakeLinear` (padrão de `tests/test_reconcile_activities.py`)**

`test_holders_paginates_and_filters` (duas páginas, `hasNextPage`/`endCursor`, ocupante na segunda); `test_queue_query_covers_todo_and_holding_states` (a query enviada contém os quatro nomes de status, `attachments(first: 20)` e `externalLinks(first: 10)`); `test_queue_heads_for_repo`; `test_issue_repo_of_returns_none_when_unresolvable`; `test_issue_repo_of_missing_issue_is_none`; `test_start_plan_workflow_already_running_returns_false` (`FakeTemporal` que levanta `WorkflowAlreadyStartedError`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_queue_activities -v`
Expected: FAIL (`No module named ...queue_activities`)

- [ ] **Step 3: Implementar**

Uma query `QUEUE_ISSUES_QUERY` (filtro `or` por `state.name.eqIgnoreCase` em `To Do` + `HOLDING_STATES`, `first: QUEUE_PAGE_SIZE`) com `ISSUE_NODE_FIELDS` + `attachments(first: 20) { nodes { url } }` + `project { name externalLinks(first: 10) { nodes { url } } }`, e um `_all_nodes()` paginado usado por `list_repo_holders` e `list_queue_heads`. `issue_repo_of` usa a query de uma issue (mesmos campos de repo de `ISSUE_REPO_QUERY`).

- [ ] **Step 4: Rodar a suíte**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/models.py src/software_factory/config.py src/software_factory/orchestration/queue_activities.py tests/test_queue_activities.py
git commit -m "feat: activities da fila de issues por repo"
```

---

### Task 3: `ClaimRepoWorkflow`, `AdvanceRepoQueueWorkflow` e registro no worker

**Files:**
- Create: `src/software_factory/orchestration/queue_workflow.py`
- Modify: `src/software_factory/orchestration/worker.py`
- Test: `tests/test_queue_workflow.py`

**Interfaces:**
- Consumes: Task 2; activity `move_issue` (`MoveIssueRequest`), `MOVE_ISSUE_TIMEOUT`/`MOVE_ISSUE_RETRY` (copie os valores, 30 s e 5 tentativas, para não importar `workflow.py` em ciclo).
- Produces:
  - `CLAIM_WORKFLOW_PREFIX = "claim-repo"`, `claim_workflow_id(repo: str) -> str` (`f"claim-repo-{repo.lower()}"`)
  - `ClaimRepoWorkflow.run(ClaimRepoInput) -> ClaimResult`: `list_repo_holders(RepoQueueRequest(repo, exclude_issue_id=issue.issue_id))`; algum → `ClaimResult(claimed=False, holders=...)`; nenhum → `move_issue(MoveIssueRequest(issue_id, to_state=STATE_IN_PLANNING, from_state=STATE_TODO, require_states=(STATE_IN_PROGRESS,)))` → `ClaimResult(claimed=True, moved=<bool>)`.
  - `async def advance_queue(request: RepoQueueRequest) -> AdvanceResult` (helper de workflow: `list_queue_heads` e `start_plan_workflow` de cada cabeça)
  - `ADVANCE_WORKFLOW_PREFIX = "advance-repo-queue"`; `AdvanceRepoQueueWorkflow.run(issue_id: str) -> AdvanceResult`: `issue_repo_of`; `None` → `AdvanceResult([], 0)`; senão `advance_queue(RepoQueueRequest(repo))`.
- Worker: registra os dois workflows e as quatro activities de `QueueActivities(linear_client, client, settings.task_queue, settings.trigger_labels)`.

- [ ] **Step 1: Testes (time-skipping, padrão de `tests/test_unblock_workflow.py`)**

`test_claim_free_repo_moves_to_in_planning` (verifica o `MoveIssueRequest` exato); `test_claim_busy_repo_does_not_move` (`move_issue` não chamado, `holders` devolvidos); `test_claim_passes_issue_as_excluded`; `test_advance_starts_head_of_issue_repo` (`started == ["plan-issue-<id>"]`); `test_advance_counts_already_running_as_skipped`; `test_advance_unresolvable_repo_does_nothing`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_queue_workflow -v`
Expected: FAIL (`No module named ...queue_workflow`)

- [ ] **Step 3: Implementar e registrar no worker**

Timeouts das activities: `list_*` e `issue_repo_of` com 2 min e `RetryPolicy(maximum_attempts=5)`; `start_plan_workflow` com 1 min e 5 tentativas.

- [ ] **Step 4: Rodar a suíte**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/queue_workflow.py src/software_factory/orchestration/worker.py tests/test_queue_workflow.py
git commit -m "feat: workflows de claim e avanço da fila por repo"
```

---

### Task 4: `PlanIssueWorkflow` pega a vez do repo

**Files:**
- Modify: `src/software_factory/orchestration/workflow.py`
- Test: `tests/test_workflow.py`

**Interfaces:**
- Consumes: `ClaimRepoWorkflow`, `claim_workflow_id`, `CLAIM_ATTEMPTS`/`CLAIM_RETRY_DELAY` (defina em `queue_workflow.py`); `queued_comment_id`, `render_queued_comment`; `upsert_comment`.
- Produces: `PlanResult(identifier, queued_behind=(...))` quando o repo está ocupado.

Sequência nova: `unfinished_blockers` → `resolve_target` → **claim** → (ocupado: `upsert_comment` do comentário de fila e `return PlanResult(queued_behind=...)`, sem sandbox) → `create_sandbox` … (o resto não muda). O `move_issue` para `In Planning` sai do workflow e passa para o claim. `moved=False` mantém o log "fora de To Do; segue sem mover".

Claim: `workflow.execute_child_workflow(ClaimRepoWorkflow.run, ClaimRepoInput(issue, target.repo), id=claim_workflow_id(target.repo))`. Em `WorkflowAlreadyStartedError`, faz `workflow.sleep(CLAIM_RETRY_DELAY)` e tenta de novo, até `CLAIM_ATTEMPTS`; esgotou → `ApplicationError(non_retryable=True)`.

- [ ] **Step 1: Testes no `tests/test_workflow.py`**

Registre `ClaimRepoWorkflow` no worker de teste e uma fake `list_repo_holders` (default `[]`).

```python
async def test_busy_repo_queues_and_comments(self):
    # holders = [Blocker("PER-1", "Login", "In Progress", "https://l/1")]
    # → result.queued_behind == ("PER-1",); upsert_comment com queued_comment_id(issue_id);
    #   nenhum create_sandbox, nenhum move_issue
async def test_free_repo_moves_via_claim(self): ...        # move_issue com to_state In Planning, from_state To Do
async def test_blocked_does_not_claim(self): ...           # bloqueado → list_repo_holders nunca chamado
async def test_repo_problem_does_not_claim(self): ...
async def test_second_claim_waits_for_first(self):
    # Fake list_repo_holders que segura a primeira chamada até um asyncio.Event e devolve [];
    # a segunda devolve o ocupante. Dois PlanIssueWorkflow do mesmo repo, ids diferentes:
    # um termina planejado, o outro com queued_behind não vazio; move_issue chamado uma vez.
```

Ajuste os testes existentes que conferem a ordem e o número de chamadas de `move_issue` (`test_happy_path`, `test_plans_even_when_planning_move_is_skipped`, `test_planning_move_failure_creates_no_sandbox`): a primeira chamada de `move_issue` passa a vir do child.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_workflow -v`
Expected: FAIL nos testes novos

- [ ] **Step 3: Implementar e atualizar a docstring do `PlanIssueWorkflow`**

- [ ] **Step 4: Rodar a suíte**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/workflow.py src/software_factory/orchestration/queue_workflow.py tests/test_workflow.py
git commit -m "feat: planejamento espera a vez do repo"
```

---

### Task 5: Gatilhos que avançam a fila (webhook e reconciliação)

**Files:**
- Modify: `src/software_factory/linear/events.py`, `src/software_factory/linear/webhook.py`, `src/software_factory/orchestration/dispatch.py`, `src/software_factory/orchestration/reconcile_workflow.py`
- Test: `tests/test_events.py`, `tests/test_webhook.py`, `tests/test_dispatch.py`, `tests/test_reconcile_workflow.py`

**Interfaces:**
- Consumes: `HOLDING_STATES`; `AdvanceRepoQueueWorkflow`, `ADVANCE_WORKFLOW_PREFIX`, `advance_queue`.
- Produces:
  - `should_release(payload: dict, trigger_labels: Iterable[str]) -> bool` (events.py): `Issue` `update` com `stateId` em `updatedFrom`, label de gatilho e `data.state.name` fora de `HOLDING_STATES`.
  - `start_advance_workflow(client, task_queue, issue_id: str, context: str = "") -> bool` (dispatch.py, import tardio como `start_unblock_workflow`).
  - `ReconcileResult` sem mudança; a reconciliação chama `advance_queue(RepoQueueRequest())` no fim e soma em `started`/`skipped`.

Webhook: a ordem continua planejamento > implementação > review e, por último, o bloco de liberação. Nele, `should_unblock` inicia o desbloqueio e `should_release` inicia o avanço (os dois, se valerem). Resposta `accepted` se algum iniciou, `duplicate` se nenhum iniciou, 503 se o Temporal falhar.

- [ ] **Step 1: Testes**

`tests/test_events.py`: `test_release_on_done_with_label`, `test_release_on_canceled_and_backlog`, `test_no_release_into_holding_state` (para `In Review`), `test_no_release_without_label`, `test_no_release_without_state_change`.
`tests/test_webhook.py`: `test_completed_with_label_starts_unblock_and_advance` (dois `start_workflow`, ids `unblock-dependents-<id>` e `advance-repo-queue-<id>`), `test_completed_without_label_only_unblocks`, `test_canceled_with_label_starts_advance`, `test_release_with_temporal_down_is_503`.
`tests/test_reconcile_workflow.py`: `test_reconcile_advances_queue_of_all_repos` (fake `list_queue_heads` recebe `RepoQueueRequest()` e uma cabeça iniciada entra em `started`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_events tests.test_webhook tests.test_dispatch tests.test_reconcile_workflow -v`
Expected: FAIL nos testes novos

- [ ] **Step 3: Implementar** (registre as fakes novas nos workers de teste da reconciliação)

- [ ] **Step 4: Rodar a suíte**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Atualizar `CLAUDE.md` e `README.md`**

`CLAUDE.md`: em "Estrutura", os módulos novos (`repo_queue.py`, `queue_activities.py`, `queue_workflow.py`) e os modelos novos; em "Webhook do Linear", um item **Uma issue por repo (PER-16)** com as regras das Global Constraints (trava = status, claim por id de repo, comentário de fila, gatilho `should_release`, FIFO por `triggered_at`, avanço na reconciliação, ocupante travado segura o repo até alguém movê-lo, label adicionada fora de `To Do` com o repo ocupado precisa ser disparada de novo); ordem de despacho com o bloco de liberação. `README.md`: a mesma regra em uma frase, na seção do fluxo.

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/linear src/software_factory/orchestration/dispatch.py src/software_factory/orchestration/reconcile_workflow.py tests CLAUDE.md README.md
git commit -m "feat: saída de issue do fluxo avança a fila do repo"
```
