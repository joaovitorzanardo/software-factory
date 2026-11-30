# Dependência entre histórias (PER-14) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uma issue bloqueada por outra que não foi concluída não é planejada e fica em `To Do`. Quando todos os bloqueadores ficam concluídos, o planejamento começa sozinho.

**Architecture:** O `PlanIssueWorkflow` passa a começar com a activity `unfinished_blockers`, que lê no
Linear as relações `blocks` que apontam para a issue (`inverseRelations`). Se algum bloqueador não
está num status de tipo `completed`, o workflow cria ou edita um comentário na issue listando os
bloqueadores (id determinístico, sem spam) e termina com `PlanResult.blocked` preenchido, antes de
`resolve_target` e de qualquer `move_issue`. A retomada tem dois caminhos: (1) o webhook vê uma issue
entrar num status `completed` e inicia o `UnblockDependentsWorkflow`, que lista as issues bloqueadas
por ela que estão em `To Do`, com label de gatilho e sem outros bloqueadores abertos, e inicia o
planejamento delas pelo `start_missed_workflow` da reconciliação; (2) a reconciliação passa a contar
o `completedAt` dos bloqueadores como gatilho do `plan`, para recuperar uma conclusão perdida com o
servidor fora (o run bloqueado anterior começou antes desse gatilho, então não conta como consumido).

**Tech Stack:** Python 3.12, Temporal (`temporalio`), FastAPI, Linear GraphQL via `httpx`, `unittest`.

**Spec:** issue PER-14 (https://linear.app/joao-vitor-zanardo/issue/PER-14): "Caso uma história que
depende de outra que não foi finalizada, a issue deve ficar em To Do. Se todas as tarefas que
bloqueiam ela foram concluídas, o fluxo segue normalmente." Regras atuais em `CLAUDE.md`, seção
"Webhook do Linear".

## Global Constraints

- Relação de bloqueio no Linear: `IssueRelation` com `type == "blocks"`; "A bloqueia B" aparece em `B.inverseRelations` com `issue = A`, e em `A.relations` com `relatedIssue = B`.
- Bloqueador concluído = `state.type == "completed"` (comparado em minúsculas). `canceled` **continua bloqueando**: o comentário diz para remover a relação se ela não vale mais.
- A checagem de bloqueadores é o **primeiro** passo do `PlanIssueWorkflow`, antes de `resolve_target` e de qualquer `move_issue` (a issue bloqueada fica no status em que está, normalmente `To Do`).
- Só o planejamento checa dependências; implementação e review não mudam.
- Id do comentário de bloqueio: UUID v4-format derivado de `sha256("blocked:" + issue_id)` (mesmo padrão de `token_usage_comment_id`), publicado com `upsert_comment`.
- Id do workflow de desbloqueio: `unblock-dependents-<issue.id>`; já rodando → webhook responde `{"status": "duplicate"}`.
- Página das relações nas queries: `RELATIONS_PAGE_SIZE = 20` (limita a complexidade da query paginada da reconciliação).
- Mudança na sequência do `PlanIssueWorkflow` e no `PlanResult`: deploy sem nenhum `plan-issue-*` rodando (regra que já está em `CLAUDE.md`).
- Testes: `PYTHONPATH=src python3 -m unittest discover -s tests`.

## Review Focus

- Bloqueador cancelado → a issue continua bloqueada e o comentário explica como liberar. Coberto na Task 1 (`test_canceled_blocker_still_blocks`).
- Relação na direção contrária (a issue **bloqueia** outra) não pode bloquear a própria issue. Coberto na Task 2 (`test_ignores_relations_where_issue_is_the_blocker`: a query só lê `inverseRelations`) e na Task 1 (`test_ignores_non_blocks_relations`).
- Issue com dois bloqueadores, só um concluído → o desbloqueio **não** inicia o planejamento. Coberto na Task 5 (`test_skips_dependent_with_other_open_blocker`).
- Run bloqueado já existe e o bloqueador é concluído com o servidor fora → a reconciliação inicia o planejamento no startup. Coberto na Task 4 (`test_plan_trigger_includes_blocker_completion`).
- Issue bloqueada **e** sem repo resolvível → só o comentário de bloqueio, sem o de "não sabe em qual repo". Coberto na Task 3 (`test_blocked_does_not_resolve_repo`).

---

### Task 1: Regras puras de dependência

**Files:**
- Create: `src/software_factory/orchestration/dependencies.py`
- Modify: `src/software_factory/orchestration/models.py` (dataclass `Blocker`)
- Test: `tests/test_dependencies.py`

**Interfaces:**
- Produces:
  - `models.Blocker(identifier: str, title: str, state: str, url: str | None)` (frozen dataclass).
  - `dependencies.COMPLETED_STATE_TYPE = "completed"`, `dependencies.RELATIONS_PAGE_SIZE = 20`.
  - `dependencies.unfinished_blockers(relations: list[dict[str, Any]]) -> list[Blocker]` — recebe os `nodes` de `inverseRelations` (`{"type", "issue": {"identifier", "title", "url", "state": {"name", "type"}}}`), devolve os de `type == "blocks"` cujo `state.type` não é `completed`, na ordem recebida.
  - `dependencies.blocker_completion_times(relations: list[dict[str, Any]]) -> list[str]` — `issue.completedAt` das relações `blocks` com `completedAt` não nulo.
  - `dependencies.blocked_comment_id(issue_id: str) -> str`.
  - `dependencies.render_blocked_comment(blockers: list[Blocker]) -> str`.

- [ ] **Step 1: Escrever os testes que falham em `tests/test_dependencies.py`**

Helper `rel(identifier, state_type, type_="blocks", completed_at=None)` monta um node. Testes:

```python
def test_open_blocker_is_unfinished(self) -> None:
    self.assertEqual(
        unfinished_blockers([rel("ENG-1", "started")]),
        [Blocker("ENG-1", "Título ENG-1", "In Progress", "https://linear.app/x/ENG-1")],
    )

def test_completed_blocker_is_finished(self) -> None:
    self.assertEqual(unfinished_blockers([rel("ENG-1", "completed")]), [])

def test_canceled_blocker_still_blocks(self) -> None:
    self.assertEqual([b.identifier for b in unfinished_blockers([rel("ENG-1", "canceled")])], ["ENG-1"])

def test_ignores_non_blocks_relations(self) -> None:
    self.assertEqual(unfinished_blockers([rel("ENG-1", "started", type_="related")]), [])

def test_state_type_case_insensitive(self) -> None:
    self.assertEqual(unfinished_blockers([rel("ENG-1", "Completed")]), [])

def test_completion_times(self) -> None:
    relations = [
        rel("ENG-1", "completed", completed_at="2026-11-20T10:00:00.000Z"),
        rel("ENG-2", "started"),
        rel("ENG-3", "completed", type_="related", completed_at="2026-11-21T10:00:00.000Z"),
    ]
    self.assertEqual(blocker_completion_times(relations), ["2026-11-20T10:00:00.000Z"])

def test_comment_id_is_stable_uuid4(self) -> None:
    self.assertEqual(blocked_comment_id("issue-1"), blocked_comment_id("issue-1"))
    self.assertNotEqual(blocked_comment_id("issue-1"), blocked_comment_id("issue-2"))
    self.assertEqual(uuid.UUID(blocked_comment_id("issue-1")).version, 4)

def test_comment_lists_blockers_and_how_to_unblock(self) -> None:
    body = render_blocked_comment([Blocker("ENG-1", "Login", "Canceled", "https://linear.app/x/ENG-1")])
    self.assertIn("**software-factory está esperando dependências.**", body)
    self.assertIn("[ENG-1](https://linear.app/x/ENG-1) Login — Canceled", body)
    self.assertIn("remova a relação", body)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_dependencies -v`
Expected: FAIL com `ModuleNotFoundError: software_factory.orchestration.dependencies`

- [ ] **Step 3: Implementar `Blocker` em `models.py` e as funções em `dependencies.py`**

`blocked_comment_id` segue `token_usage_comment_id` (`token_usage.py:175`), com o prefixo `blocked:`. Texto fixo do comentário:

```text
**software-factory está esperando dependências.**

Esta issue só será planejada quando todas as issues que a bloqueiam estiverem concluídas:

- [ENG-1](url) Login — Canceled

O planejamento começa sozinho quando a última for concluída. Se uma delas não é mais dependência (ex.: foi cancelada), remova a relação e dispare o planejamento de novo.
```

Sem `url`, a linha usa só o identifier (`- ENG-1 Login — Canceled`).

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_dependencies -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/dependencies.py src/software_factory/orchestration/models.py tests/test_dependencies.py
git commit -m "feat: regras puras de dependência entre issues"
```

---

### Task 2: Activity `unfinished_blockers`

**Files:**
- Modify: `src/software_factory/orchestration/linear_activities.py`
- Modify: `src/software_factory/orchestration/worker.py` (registrar a activity)
- Test: `tests/test_linear_activities.py`

**Interfaces:**
- Consumes: `dependencies.unfinished_blockers`, `RELATIONS_PAGE_SIZE`, `models.Blocker` (Task 1).
- Produces: `LinearActivities.unfinished_blockers(self, issue_id: str) -> list[Blocker]` (`@activity.defn`, nome `unfinished_blockers`). Issue inexistente → `ApplicationError(non_retryable=True)`, como em `move_issue`.

- [ ] **Step 1: Conferir o formato real da API (spike, sem commit)**

Crie no Linear duas issues de teste, A bloqueando B, e rode com a `LINEAR_API_KEY` do `.env`:

```bash
curl -s https://api.linear.app/graphql -H "Authorization: $LINEAR_API_KEY" -H 'Content-Type: application/json' \
  --data '{"query":"query($id:String!){issue(id:$id){inverseRelations(first:20){nodes{type issue{identifier title url completedAt state{name type}}}} relations(first:20){nodes{type relatedIssue{identifier}}}}}","variables":{"id":"<B>"}}'
```

Expected: em `inverseRelations.nodes` um node `{"type": "blocks", "issue": {"identifier": "<A>", ...}}`. Se o Linear devolver o bloqueio com outro `type` (ex.: `blocked_by` em `relations`), pare e ajuste a Task 1 antes de seguir.

- [ ] **Step 2: Escrever os testes que falham (classe `TestUnfinishedBlockers`, no estilo de `TestMoveIssue`)**

```python
async def test_returns_open_blockers(self) -> None:
    # resposta com um blocks started e um blocks completed
    blockers = await self.run_activity("issue-1", response_with([rel("ENG-1", "started"), rel("ENG-2", "completed")]))
    self.assertEqual([b.identifier for b in blockers], ["ENG-1"])
    body = json.loads(self.requests[0].content)
    self.assertEqual(body["variables"], {"id": "issue-1"})

async def test_ignores_relations_where_issue_is_the_blocker(self) -> None:
    await self.run_activity("issue-1", response_with([]))
    query = json.loads(self.requests[0].content)["query"]
    self.assertIn("inverseRelations(first: 20)", query)
    self.assertNotIn("relatedIssue", query)

async def test_missing_issue_is_non_retryable(self) -> None:
    with self.assertRaises(ApplicationError) as ctx:
        await self.run_activity("issue-1", {"data": {"issue": None}})
    self.assertTrue(ctx.exception.non_retryable)
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_linear_activities -v`
Expected: FAIL com `AttributeError: 'LinearActivities' object has no attribute 'unfinished_blockers'`

- [ ] **Step 4: Implementar a query `BLOCKERS_QUERY` e a activity; registrar `linear.unfinished_blockers` na lista de activities do `worker.py`**

- [ ] **Step 5: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_linear_activities -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/linear_activities.py src/software_factory/orchestration/worker.py tests/test_linear_activities.py
git commit -m "feat: activity unfinished_blockers lê os bloqueadores da issue"
```

---

### Task 3: `PlanIssueWorkflow` para em issue bloqueada

**Files:**
- Modify: `src/software_factory/orchestration/workflow.py`
- Modify: `src/software_factory/orchestration/models.py` (`PlanResult`)
- Test: `tests/test_workflow.py`

**Interfaces:**
- Consumes: activity `unfinished_blockers` (Task 2), `blocked_comment_id` e `render_blocked_comment` (Task 1), activity `upsert_comment` (já existe).
- Produces: `PlanResult(identifier: str, plan: str = "", sandbox_id: str = "", branch: str = "", blocked: tuple[str, ...] = ())` — `blocked` = identifiers dos bloqueadores abertos; vazio no caminho normal.

- [ ] **Step 1: Escrever os testes que falham**

No `FakeActivities`, parâmetro `blockers: list[Blocker] | None = None` e a activity fake `unfinished_blockers` (anota `"unfinished_blockers"` em `calls`, devolve a lista); guarde os `CommentRequest` do `upsert_comment` em `self.upserts`. Registre `fake.unfinished_blockers` no `Worker`. Ajuste `test_happy_path` (e as outras listas de `calls`) para começar com `"unfinished_blockers"`.

```python
async def test_blocked_stays_put_and_comments(self) -> None:
    blocker = Blocker("ENG-1", "Login", "In Progress", None)
    fake = FakeActivities(blockers=[blocker])
    result = await self.run_workflow(fake)
    self.assertEqual(result, PlanResult(identifier="ENG-12", blocked=("ENG-1",)))
    self.assertEqual(fake.calls, ["unfinished_blockers", "upsert_comment"])
    self.assertEqual(fake.moves, [])
    self.assertEqual(fake.upserts[0].comment_id, blocked_comment_id("issue-1"))
    self.assertEqual(fake.upserts[0].body, render_blocked_comment([blocker]))

async def test_blocked_does_not_resolve_repo(self) -> None:
    fake = FakeActivities(blockers=[Blocker("ENG-1", "Login", "Todo", None)], repo_problem="sem projeto")
    await self.run_workflow(fake)
    self.assertNotIn("resolve_repo", fake.calls)
    self.assertEqual(fake.comments, [])
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_workflow -v`
Expected: FAIL (activity `unfinished_blockers` não chamada / `PlanResult` sem `blocked`)

- [ ] **Step 3: Implementar**

`PlanResult` com os defaults da interface. No `run`, antes de `resolve_target`: `execute_activity("unfinished_blockers", issue.issue_id, start_to_close_timeout=MOVE_ISSUE_TIMEOUT, retry_policy=MOVE_ISSUE_RETRY, result_type=list[Blocker])`; se não vazia, `upsert_comment` com `CommentRequest(issue.issue_id, blocked_comment_id(issue.issue_id), render_blocked_comment(blockers))` (mesmo timeout/retry), log `info` e `return PlanResult(identifier=issue.identifier, blocked=tuple(b.identifier for b in blockers))`. Atualize a docstring da classe.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_workflow -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/workflow.py src/software_factory/orchestration/models.py tests/test_workflow.py
git commit -m "feat: planejamento não começa com bloqueador aberto"
```

---

### Task 4: Reconciliação conta a conclusão dos bloqueadores

**Files:**
- Modify: `src/software_factory/orchestration/reconcile.py` (`trigger_time`)
- Modify: `src/software_factory/orchestration/reconcile_activities.py` (query)
- Test: `tests/test_reconcile.py`, `tests/test_reconcile_activities.py`

**Interfaces:**
- Consumes: `dependencies.blocker_completion_times`, `RELATIONS_PAGE_SIZE` (Task 1).
- Produces: `reconcile_activities.ISSUE_NODE_FIELDS: str` — os campos do node de issue usados por `pending_issue` (os de hoje + `inverseRelations(first: 20) { nodes { type issue { identifier title url completedAt state { name type } } } }`); `PENDING_ISSUES_QUERY` passa a usá-lo. A Task 5 reaproveita `ISSUE_NODE_FIELDS`.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/test_reconcile.py`, `node()` ganha `relations: list[dict] | None = None` (vira `"inverseRelations": {"nodes": relations or []}`):

```python
def test_plan_trigger_includes_blocker_completion(self) -> None:
    relations = [{"type": "blocks", "issue": {"identifier": "ENG-1", "completedAt": "2026-11-20T10:00:00.000Z", "state": {"type": "completed"}}}]
    pending = pending_issue(node("To Do", [FEATURE], relations=relations), TRIGGERS)
    self.assertEqual(pending.triggered_at, "2026-11-20T10:00:00.000Z")

def test_implement_trigger_ignores_blocker_completion(self) -> None:
    # mesma relação, issue em In Progress sem history → createdAt
    ...
    self.assertEqual(pending.triggered_at, CREATED)

def test_node_without_relations_keeps_old_trigger(self) -> None:
    n = node("To Do", [FEATURE]); del n["inverseRelations"]
    self.assertEqual(pending_issue(n, TRIGGERS).triggered_at, CREATED)
```

Em `tests/test_reconcile_activities.py`: `self.assertIn("inverseRelations(first: 20)", query)` no teste que já inspeciona a query de `list_pending_issues`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_reconcile tests.test_reconcile_activities -v`
Expected: FAIL nos três testes novos

- [ ] **Step 3: Implementar**

Em `trigger_time`, ramo `KIND_PLAN`: somar `blocker_completion_times((node.get("inverseRelations") or {}).get("nodes") or [])` aos candidatos. Extrair `ISSUE_NODE_FIELDS` e usá-lo em `PENDING_ISSUES_QUERY`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_reconcile tests.test_reconcile_activities -v`
Expected: PASS

- [ ] **Step 5: Conferir a query real (sem commit)**

Rode `PENDING_ISSUES_QUERY` com `curl` como no Step 1 da Task 2. Expected: resposta sem `errors` (em especial, sem erro de complexidade). Se o Linear recusar por complexidade, reduza `ISSUES_PAGE_SIZE` para 25 e repita.

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/reconcile.py src/software_factory/orchestration/reconcile_activities.py tests/test_reconcile.py tests/test_reconcile_activities.py
git commit -m "feat: reconciliação recupera planejamento desbloqueado"
```

---

### Task 5: `UnblockDependentsWorkflow` e sua activity

**Files:**
- Create: `src/software_factory/orchestration/unblock_workflow.py`
- Modify: `src/software_factory/orchestration/reconcile_activities.py` (activity nova)
- Modify: `src/software_factory/orchestration/models.py` (`UnblockInput`, `UnblockResult`)
- Modify: `src/software_factory/orchestration/worker.py` (registrar workflow e activity)
- Test: `tests/test_unblock_workflow.py`, `tests/test_reconcile_activities.py`

**Interfaces:**
- Consumes: `ISSUE_NODE_FIELDS` (Task 4), `pending_issue` (`reconcile.py`), `unfinished_blockers` (Task 1), activity `start_missed_workflow` (existente).
- Produces:
  - `models.UnblockInput(issue_id: str, trigger_labels: tuple[str, ...])`, `models.UnblockResult(started: list[str], skipped: int)`.
  - `ReconcileActivities.list_unblocked_dependents(self, request: UnblockInput) -> list[PendingIssue]` — query `issue(id) { relations(first: 20) { nodes { type relatedIssue { ISSUE_NODE_FIELDS } } } }`; para cada `type == "blocks"`: `pending_issue(relatedIssue, trigger_labels)` com `kind == "plan"` **e** `unfinished_blockers(relatedIssue.inverseRelations.nodes) == []`.
  - `unblock_workflow.UnblockDependentsWorkflow.run(request: UnblockInput) -> UnblockResult`; `UNBLOCK_WORKFLOW_PREFIX = "unblock-dependents"`.

- [ ] **Step 1: Escrever os testes que falham da activity (em `tests/test_reconcile_activities.py`)**

```python
async def test_lists_dependent_in_todo_with_label(self) -> None:
    # relations: blocks → ENG-20 em To Do com Feature, bloqueador ENG-12 completed
    pendings = await self.run_list(UnblockInput("issue-1", TRIGGERS), response)
    self.assertEqual([p.issue.identifier for p in pendings], ["ENG-20"])
    self.assertEqual(pendings[0].kind, "plan")

async def test_skips_dependent_with_other_open_blocker(self) -> None:
    # ENG-20 também bloqueada por ENG-13 started
    self.assertEqual(await self.run_list(...), [])

async def test_skips_dependent_outside_todo_or_without_label(self) -> None:
    # ENG-21 em Backlog com Feature; ENG-22 em To Do sem label de gatilho
    self.assertEqual(await self.run_list(...), [])

async def test_skips_non_blocks_relation(self) -> None:
    # type related → []
```

- [ ] **Step 2: Escrever os testes que falham do workflow (`tests/test_unblock_workflow.py`, no estilo de `tests/test_reconcile_workflow.py`)**

```python
async def test_starts_unblocked_and_counts_skipped(self) -> None:
    # fake list_unblocked_dependents → 2 pendings; fake start_missed_workflow → True, False
    result = await self.run_workflow(fake)
    self.assertEqual(result, UnblockResult(started=["plan-issue-issue-20"], skipped=1))

async def test_no_dependents(self) -> None:
    self.assertEqual(await self.run_workflow(FakeActivities([])), UnblockResult(started=[], skipped=0))
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_reconcile_activities tests.test_unblock_workflow -v`
Expected: FAIL (`ImportError`/`AttributeError`)

- [ ] **Step 4: Implementar**

A activity com o mesmo timeout/retry de `list_pending_issues` no workflow; o laço de `start_missed_workflow` igual ao de `ReconcileIssuesWorkflow` (o run bloqueado começou antes do `completedAt` do bloqueador, que é o gatilho calculado por `trigger_time`, então o planejamento é iniciado). Limite aceito: um run bloqueado
que começou menos de `CLOCK_SKEW_TOLERANCE` (2 min) antes da conclusão do bloqueador conta como
consumido e o desbloqueio é pulado; a pessoa dispara o planejamento de novo. Registre `UnblockDependentsWorkflow` e `reconcile.list_unblocked_dependents` no `worker.py`.

- [ ] **Step 5: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_reconcile_activities tests.test_unblock_workflow -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/unblock_workflow.py src/software_factory/orchestration/reconcile_activities.py src/software_factory/orchestration/models.py src/software_factory/orchestration/worker.py tests/test_unblock_workflow.py tests/test_reconcile_activities.py
git commit -m "feat: UnblockDependentsWorkflow planeja as issues desbloqueadas"
```

---

### Task 6: Webhook dispara o desbloqueio na conclusão + docs

**Files:**
- Modify: `src/software_factory/linear/events.py` (`should_unblock`)
- Modify: `src/software_factory/orchestration/dispatch.py` (`start_unblock_workflow`)
- Modify: `src/software_factory/linear/webhook.py`
- Modify: `tests/payloads.py` (estados de exemplo)
- Test: `tests/test_events.py`, `tests/test_dispatch.py`, `tests/test_webhook.py`
- Modify: `CLAUDE.md`, `README.md`

**Interfaces:**
- Consumes: `UnblockDependentsWorkflow`, `UnblockInput`, `UNBLOCK_WORKFLOW_PREFIX` (Task 5).
- Produces:
  - `events.should_unblock(payload: dict[str, Any]) -> bool` — `type == "Issue"`, `action == "update"`, `"stateId" in updatedFrom` e `data.state.type` (minúsculo) `== "completed"`. **Não** exige label de gatilho (o bloqueador pode ser qualquer issue).
  - `dispatch.start_unblock_workflow(client, task_queue: str, issue_id: str, trigger_labels: tuple[str, ...], context: str = "") -> bool` — id `unblock-dependents-<issue_id>`; `WorkflowAlreadyStartedError` → False.

- [ ] **Step 1: Estados de exemplo em `tests/payloads.py`**

```python
DONE = {"id": "s-done", "name": "Done", "type": "completed"}
CANCELED = {"id": "s-canceled", "name": "Canceled", "type": "canceled"}
```

- [ ] **Step 2: Escrever os testes que falham**

`tests/test_events.py`:

```python
def test_unblock_on_entering_completed_state(self) -> None:
    self.assertTrue(should_unblock(issue_payload("update", updated_from={"stateId": "s-x"}, state=DONE)))

def test_unblock_without_trigger_label(self) -> None:
    self.assertTrue(should_unblock(issue_payload("update", labels=[DOCS], updated_from={"stateId": "s-x"}, state=DONE)))

def test_no_unblock_on_canceled(self) -> None:
    self.assertFalse(should_unblock(issue_payload("update", updated_from={"stateId": "s-x"}, state=CANCELED)))

def test_no_unblock_when_state_did_not_change(self) -> None:
    self.assertFalse(should_unblock(issue_payload("update", updated_from={"title": "x"}, state=DONE)))
```

`tests/test_dispatch.py`: `start_unblock_workflow` chama `start_workflow` com `id="unblock-dependents-issue-1"` e `UnblockInput("issue-1", ("Bug", "Feature"))`; com `WorkflowAlreadyStartedError` devolve False.

`tests/test_webhook.py`:

```python
def test_completed_starts_unblock_workflow(self) -> None:
    # payload update → Done sem label; resposta {"status": "accepted"}; FakeTemporalClient vê id "unblock-dependents-issue-uuid"
def test_completed_with_unblock_running_is_duplicate(self) -> None:
def test_completed_with_temporal_down_is_503(self) -> None:
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_events tests.test_dispatch tests.test_webhook -v`
Expected: FAIL (`ImportError: should_unblock`)

- [ ] **Step 4: Implementar**

No `linear_webhook`, depois do bloco `plan > implement > review` e antes do `return {"status": "ignored"}`: se `should_unblock(payload)`, `start_unblock_workflow(request.app.state.temporal, settings.task_queue, payload["data"]["id"], tuple(sorted(settings.trigger_labels)), f"delivery={delivery_id}")`, com o mesmo tratamento de erro (exceção → 503) e resposta `accepted`/`duplicate` do caminho de issue.

- [ ] **Step 5: Rodar a suíte inteira**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: `OK`

- [ ] **Step 6: Atualizar `CLAUDE.md` e `README.md`**

Em `CLAUDE.md`: na "Estrutura", `dependencies.py` e `unblock_workflow.py` (e `Blocker`, `UnblockInput`, `UnblockResult` na lista de `models.py`; `unfinished_blockers` em `linear_activities.py`; `list_unblocked_dependents` em `reconcile_activities.py`). Em "Webhook do Linear", um item **Dependências**: checagem antes de `resolve_target`, `completed` libera e `canceled` não, comentário `upsert_comment` com id `sha256("blocked:" + issue_id)`, gatilho do desbloqueio (`update` com `stateId` e `state.type == "completed"`, sem exigir label, id `unblock-dependents-<id>`), e na "Reconciliação" o `completedAt` dos bloqueadores como gatilho do `plan`. No `README.md`, o mesmo comportamento na seção do fluxo de planejamento.

- [ ] **Step 7: Commit**

```bash
git add src/software_factory/linear/events.py src/software_factory/orchestration/dispatch.py src/software_factory/linear/webhook.py tests/payloads.py tests/test_events.py tests/test_dispatch.py tests/test_webhook.py CLAUDE.md README.md
git commit -m "feat: conclusão de issue dispara o planejamento das que ela bloqueava"
```

---

## Nota sobre o plano do gatilho em To Do

`docs/superpowers/plans/2026-11-30-backlog-to-todo-trigger.md` também mexe no ramo `KIND_PLAN` de
`trigger_time` (entrada em `To Do` como gatilho). Os dois planos são independentes; se ambos forem
implementados, os candidatos do `plan` são a união: `createdAt`, adição de label, entrada em `To Do`
e `completedAt` dos bloqueadores.
