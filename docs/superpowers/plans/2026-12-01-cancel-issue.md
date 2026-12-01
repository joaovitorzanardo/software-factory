# Cancelar execução de issue (PER-22) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Quando uma issue com label de gatilho entra num status do tipo `canceled`, a fábrica interrompe na hora o planejamento, a implementação ou a review em andamento e desfaz o que fez no repo: fecha a PR aberta de `factory/<ID>` e apaga a branch.

**Architecture:** O webhook reconhece a entrada em `canceled` (`should_cancel`) e inicia um novo `CancelIssueWorkflow` (id `cancel-issue-<issue.id>`). O workflow (1) pede ao Temporal o cancelamento de `plan-issue-<id>`, `implement-issue-<id>` e `review-issue-<id>` e espera que fechem (activity `stop_issue_workflows`); o `finally` de cada um já destrói o sandbox; (2) resolve o repo (`resolve_repo`, sem comentar o problema); (3) faz o rollback (`rollback_branch`: fecha a PR, apaga a branch, detecta PR já mergeada); (4) comenta o resultado na issue e publica o relatório de tokens. Os workflows existentes passam a propagar o cancelamento (sem engoli-lo em `except ActivityError`), e as activities que escrevem no GitHub esperam terminar antes de o workflow fechar (`WAIT_CANCELLATION_COMPLETED`), para nenhum push, PR ou merge acontecer depois do rollback.

**Tech Stack:** Python 3.12, temporalio, FastAPI, httpx (API REST do GitHub), unittest.

**Spec:** Issue Linear PER-22 ("Caso uma issue que esteja sendo implementada pelo sistema seja movida para o status Canceled, o sistema deve interromper a implementação e voltar o repositório para o estado anterior") + decisões do usuário em 2026-12-01:
- "Voltar o repo" = fechar a PR aberta de `factory/<ID>` e apagar a branch. A branch default nunca é tocada; com a PR já mergeada, **não** reverte, só avisa no comentário.
- Vale para as três etapas (plano, implementação, review) e faz a limpeza mesmo sem workflow rodando.

## Global Constraints

- Gatilho: `Issue` `update` com `stateId` em `updatedFrom`, `data.state.type == "canceled"` (case-insensitive), em issue com label de gatilho. Ordem de despacho no webhook: **cancelamento** > planejamento > implementação > review > desbloqueio.
- Id do workflow: `cancel-issue-<issue.id>`; já rodando → `{"status": "duplicate"}`; Temporal fora → 503.
- Workflows interrompidos: `plan-issue-<id>`, `implement-issue-<id>`, `review-issue-<id>` (prefixos de `dispatch.ISSUE_WORKFLOWS`).
- Workflows seguem determinísticos; todo I/O em activities com timeout e retry explícitos; activities idempotentes.
- Permissões do GitHub App não mudam: fechar PR = Pull requests: write; apagar branch = Contents: write.
- Textos para o usuário em pt-BR, como o resto do código.
- Testes: `PYTHONPATH=src python3 -m unittest discover -s tests` verde ao fim de cada task.
- Atualizar `CLAUDE.md` e `README.md` (Diretrizes gerais do projeto).

## Review Focus

1. **Cancelamento engolido por `except ActivityError`**: um cancelamento que chega durante `publish_token_usage` ou `attach_link` vira warning e o workflow segue (move a issue para In Progress/In Review). Esperado: o workflow termina cancelado. Teste na Task 3 (`test_cancel_during_token_report_propagates`).
2. **Push/PR/merge depois do rollback**: `commit_*`, `open_pull_request` e `merge_pull_request` não mandam heartbeat; com o `TRY_CANCEL` padrão o workflow fecha enquanto a activity ainda empurra, e a branch apagada volta. Esperado: o workflow só fecha depois de a activity terminar. Teste na Task 3 (`test_cancel_waits_for_commit_to_finish`).
3. **Issue cancelada que a fábrica nunca tocou** (cancelada em To Do, sem branch nem workflow): o esperado é nenhum comentário. Teste na Task 5 (`test_nothing_to_undo_posts_no_comment`).
4. **PR já mergeada** (cancelada depois do merge, ou durante `merge_pull_request`): o esperado é não reverter a default e dizer isso no comentário. Testes nas Tasks 2 e 4.
5. **Repo não resolvido** (projeto sem link, `.factory.toml` sumiu): o esperado é parar os workflows mesmo assim, não postar o comentário "não sabe em qual repo trabalhar" e não falhar o workflow. Teste na Task 5 (`test_repo_problem_still_stops_and_reports`).

---

### Task 1: Gatilho `should_cancel`

**Files:**
- Modify: `src/software_factory/linear/events.py`
- Test: `tests/test_events.py`

**Interfaces:**
- Produces: `CANCELED_STATE_TYPE = "canceled"` e `should_cancel(payload: dict[str, Any], trigger_labels: Iterable[str]) -> bool` em `events.py`.

- [ ] **Step 1: Escrever os testes que falham** (usar `issue_payload` e `CANCELED`, `TODO`, `FEATURE` de `tests/payloads.py`)

```python
def test_cancel_on_entering_canceled_with_label(self):
    p = issue_payload("update", [FEATURE], {"stateId": "s-progress"}, state=CANCELED)
    self.assertTrue(should_cancel(p, ["feature"]))

def test_no_cancel_without_label(self):
    p = issue_payload("update", [DOCS], {"stateId": "s-progress"}, state=CANCELED)
    self.assertFalse(should_cancel(p, ["feature"]))

def test_no_cancel_without_state_change(self):
    p = issue_payload("update", [FEATURE], {"title": "x"}, state=CANCELED)
    self.assertFalse(should_cancel(p, ["feature"]))

def test_no_cancel_on_other_state(self):
    p = issue_payload("update", [FEATURE], {"stateId": "s-progress"}, state=TODO)
    self.assertFalse(should_cancel(p, ["feature"]))

def test_no_cancel_on_create(self):
    self.assertFalse(should_cancel(issue_payload("create", [FEATURE], state=CANCELED), ["feature"]))
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_events -v`
Expected: FAIL com `ImportError: cannot import name 'should_cancel'`

- [ ] **Step 3: Implementar `should_cancel`**: mesmo formato de `should_unblock` (tipo, `update`, `stateId` em `updatedFrom`, `state.type` em minúsculas == `CANCELED_STATE_TYPE`) e ainda `bool(_trigger_label_ids(data, trigger_labels))`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_events -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/linear/events.py tests/test_events.py
git commit -m "feat: gatilho de cancelamento de issue (PER-22)"
```

---

### Task 2: Rollback de `factory/<ID>` no GitHub

**Files:**
- Modify: `src/software_factory/github/client.py`
- Modify: `src/software_factory/orchestration/models.py`
- Modify: `src/software_factory/orchestration/github_activities.py`
- Test: `tests/test_github_client.py`, `tests/test_github_activities.py`

**Interfaces:**
- Produces (client):
  - `GitHubClient.close_pull(number: int) -> None`: `PATCH /repos/{repo}/pulls/{number}` com `{"state": "closed"}`, via `_request`.
  - `GitHubClient.find_merged_pull(head: str) -> dict[str, Any] | None`: `GET /repos/{repo}/pulls` com `head=<owner>:<head>`, `state=closed`; a primeira com `merged_at` não nulo, senão None.
  - `GitHubClient.delete_branch(branch: str) -> bool`: `DELETE /repos/{repo}/git/refs/heads/{branch}`; 204 → True; 404 ou 422 (ref inexistente) → False; o resto passa por `_check`.
- Produces (models): `@dataclass(frozen=True) class RollbackResult: closed_pull: str = ""; merged_pull: str = ""; branch_deleted: bool = False`, com a property `changed -> bool` (True se qualquer campo estiver preenchido).
- Produces (activity): `GitHubActivities.rollback_branch(request: BranchRequest) -> RollbackResult`.

- [ ] **Step 1: Testes do client** (padrão `make_client` de `tests/test_github_client.py`)
  - `test_close_pull`: método `PATCH`, path `/repos/acme/app/pulls/7`, corpo JSON `{"state": "closed"}`.
  - `test_find_merged_pull_skips_closed_unmerged`: resposta `[{"number": 1, "merged_at": None}, {"number": 2, "merged_at": "2026-12-01T00:00:00Z"}]` → devolve o de `number == 2`; params `head == "acme:factory/ENG-12"`, `state == "closed"`.
  - `test_find_merged_pull_none`: resposta `[]` → `None`.
  - `test_delete_branch`: 204 → `True`; método `DELETE`, path `/repos/acme/app/git/refs/heads/factory/ENG-12`.
  - `test_delete_branch_missing`: 422 `{"message": "Reference does not exist"}` → `False`; 404 → `False`.
  - `test_delete_branch_forbidden`: 403 → `ApplicationError` com `non_retryable=True`.

- [ ] **Step 2: Testes da activity** (fake de `GitHubClients` como em `tests/test_github_activities.py`)
  - `test_rollback_closes_open_pull_and_deletes_branch`: PR aberta `{"number": 7, "html_url": "https://github.com/acme/app/pull/7"}` → `close_pull(7)` chamado antes de `delete_branch("factory/ENG-12")`; resultado `RollbackResult(closed_pull="https://github.com/acme/app/pull/7", branch_deleted=True)`.
  - `test_rollback_reports_merged_pull`: sem PR aberta, `find_merged_pull` devolve `html_url` `.../pull/5` → `RollbackResult(merged_pull=".../pull/5", branch_deleted=True)`; `close_pull` não é chamado.
  - `test_rollback_nothing_to_undo`: sem PR, branch inexistente → `RollbackResult()` e `changed is False`.

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_github_client tests.test_github_activities -v`
Expected: FAIL (`AttributeError` nos métodos novos / `ImportError: RollbackResult`)

- [ ] **Step 4: Implementar** os três métodos do client, `RollbackResult` em `models.py` e `rollback_branch` (`@activity.defn`): `head = plan_branch(identifier)`; PR aberta → fecha; senão procura PR mergeada (só para relatar); por fim `delete_branch(head)`. Idempotente: num retry a PR já fechada e a branch já apagada dão `RollbackResult()` parcial, e isso é aceitável.

- [ ] **Step 5: Rodar e ver passar** (mesmo comando) → PASS

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/github/client.py src/software_factory/orchestration/models.py src/software_factory/orchestration/github_activities.py tests/test_github_client.py tests/test_github_activities.py
git commit -m "feat: rollback de factory/<ID> (fecha a PR e apaga a branch) (PER-22)"
```

---

### Task 3: Workflows existentes param limpos ao serem cancelados

**Files:**
- Modify: `src/software_factory/orchestration/sessions.py` (`failure_message`, novo `is_cancellation`, `_commit`)
- Modify: `src/software_factory/orchestration/token_reporting.py`
- Modify: `src/software_factory/orchestration/workflow.py` (`commit_plan`, `attach_link`)
- Modify: `src/software_factory/orchestration/implement_workflow.py` (`open_pull_request`)
- Modify: `src/software_factory/orchestration/review_workflow.py` (`merge_pull_request`)
- Test: `tests/test_implement_workflow.py`, `tests/test_workflow.py`, `tests/test_review_workflow.py`

**Interfaces:**
- Produces: `is_cancellation(error: BaseException) -> bool` em `sessions.py`: True para `asyncio.CancelledError`, para `temporalio.exceptions.CancelledError` e para `ActivityError` cuja `cause` seja `CancelledError`. `failure_message` passa a usá-lo. Como `workflow.py` é importado por `sessions.py`, o helper fica num módulo sem dependências, **`orchestration/cancellation.py`** (criado aqui, reaproveitado na Task 5), e `sessions.py` o reexporta.
- Produces: `cancellation_type=ActivityCancellationType.WAIT_CANCELLATION_COMPLETED` (de `temporalio.workflow`) em `commit_plan`, `commit_implementation` (`SessionWorkflow._commit`), `open_pull_request` e `merge_pull_request`.

- [ ] **Step 1: Testes que falham**. Padrão: `handle = await env.client.start_workflow(...)`; a activity fake marca um `asyncio.Event` ao começar; o teste espera o evento, faz `await handle.cancel()` e `with self.assertRaises(WorkflowFailureError) as ctx: await handle.result()`, com `isinstance(ctx.exception.cause, CancelledError)`. A fake que deve receber o cancelamento faz um loop de `activity.heartbeat(); await asyncio.sleep(0.1)` (o workflow já passa `heartbeat_timeout`).
  - `test_implement.test_cancel_during_session_kills_sandbox`: cancela durante `implement_plan` → `kill_sandbox` chamado com o sandbox criado; `commit_implementation`, `open_pull_request` e `move_issue` para In Review **não** chamados.
  - `test_implement.test_cancel_while_waiting_answer`: workflow parado em `_ask` (análise devolve `question`) → cancelado; nenhuma sessão nova.
  - `test_implement.test_cancel_waits_for_commit_to_finish`: a fake `commit_implementation` marca o evento, dorme 0,5 s **sem** heartbeat e grava `finished = True`; depois do cancel, `finished` já é True quando `handle.result()` levanta.
  - `test_workflow.test_cancel_during_plan_kills_sandbox`: cancela durante `generate_plan` → `kill_sandbox` chamado; `commit_plan`, `attach_link` e o `move_issue` para In Progress não chamados.
  - `test_workflow.test_cancel_during_token_report_propagates`: a fake `token_usage_report` faz loop com heartbeat; cancelar ali termina o workflow cancelado e **não** chama o `move_issue` para In Progress.
  - `test_review.test_cancel_during_review_kills_sandbox`: cancela durante `review_pull` → `kill_sandbox` chamado, `merge_pull_request` não.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_implement_workflow tests.test_workflow tests.test_review_workflow -v`
Expected: `test_cancel_during_token_report_propagates` e `test_cancel_waits_for_commit_to_finish` FALHAM; os testes de sandbox já podem passar (o `finally` existe), e eles ficam como regressão.

- [ ] **Step 3: Implementar**
  - `cancellation.py` com `is_cancellation`; `failure_message` re-levanta quando `is_cancellation(error)`.
  - `publish_token_usage` e o `except ActivityError` do `attach_link`: `if is_cancellation(error): raise` antes do warning.
  - `cancellation_type=WAIT_CANCELLATION_COMPLETED` nas quatro chamadas listadas em Interfaces.

- [ ] **Step 4: Rodar a suíte inteira**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration tests
git commit -m "fix: workflows propagam o cancelamento e não escrevem no GitHub depois dele (PER-22)"
```

---

### Task 4: Activity `stop_issue_workflows`

**Files:**
- Create: `src/software_factory/orchestration/cancel_activities.py`
- Test: `tests/test_cancel_activities.py`

**Interfaces:**
- Consumes: `dispatch.ISSUE_WORKFLOWS` / `issue_workflow_id(kind, issue_id)`.
- Produces: `class CancelActivities: __init__(self, temporal: Any)`, com `@activity.defn async def stop_issue_workflows(self, issue_id: str) -> list[str]`, que devolve os ids que estavam rodando e foram cancelados, na ordem plan, implement, review. Constante `STOP_POLL_INTERVAL_S = 5`.

- [ ] **Step 1: Testes que falham** (`temporalio.testing.ActivityEnvironment`; client fake com `get_workflow_handle(id)` → handle com `describe()` (objeto com `.status`), `cancel()`; `describe` de id inexistente levanta `RPCError(..., RPCStatusCode.NOT_FOUND, b"")`)
  - `test_cancels_only_running`: implement `RUNNING`, review `COMPLETED`, plan inexistente → devolve `["implement-issue-issue-1"]`; `cancel()` chamado só no implement.
  - `test_waits_until_closed`: o implement responde `RUNNING`, `RUNNING` e depois `CANCELED` nos `describe` seguintes → a activity só retorna depois do terceiro `describe`, com heartbeat a cada volta (`STOP_POLL_INTERVAL_S` trocado por 0 no teste).
  - `test_nothing_running`: todos inexistentes → `[]`, sem `cancel()`.
  - `test_other_rpc_error_propagates`: `UNAVAILABLE` no `describe` → levanta (o Temporal retenta).

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_cancel_activities -v`
Expected: FAIL com `ModuleNotFoundError`

- [ ] **Step 3: Implementar**: para cada kind de `ISSUE_WORKFLOWS`, `describe()`; `status == WorkflowExecutionStatus.RUNNING` → `cancel()`. Depois, enquanto algum cancelado seguir `RUNNING`: `activity.heartbeat()` e `asyncio.sleep(STOP_POLL_INTERVAL_S)`. `cancel()` de um workflow que fechou entre o `describe` e o `cancel` (`NOT_FOUND`) é ignorado.

- [ ] **Step 4: Rodar e ver passar** (mesmo comando) → PASS

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/cancel_activities.py tests/test_cancel_activities.py
git commit -m "feat: activity que cancela e espera os workflows da issue (PER-22)"
```

---

### Task 5: `CancelIssueWorkflow` e comentário

**Files:**
- Modify: `src/software_factory/orchestration/cancellation.py` (criado na Task 3)
- Create: `src/software_factory/orchestration/cancel_workflow.py`
- Modify: `src/software_factory/orchestration/models.py`
- Modify: `src/software_factory/orchestration/worker.py`
- Test: `tests/test_cancellation.py`, `tests/test_cancel_workflow.py`

**Interfaces:**
- Consumes: `stop_issue_workflows(issue_id: str) -> list[str]` (Task 4), `rollback_branch(BranchRequest) -> RollbackResult` (Task 2), `resolve_repo(PlanIssueInput) -> RepoResolution`, `post_comment(CommentRequest) -> str`, `publish_token_usage(issue_id)`.
- Produces:
  - `models.CancelResult(identifier: str, stopped: tuple[str, ...] = (), rollback: RollbackResult | None = None, problem: str = "")`.
  - `cancellation.CANCEL_WORKFLOW_PREFIX = "cancel-issue"`.
  - `cancellation.render_cancel_comment(identifier: str, stopped: Sequence[str], rollback: RollbackResult | None, problem: str) -> str | None`: None quando não há nada a relatar (`not stopped` e (`rollback` é None ou `not rollback.changed`)).
  - `CancelIssueWorkflow.run(issue: PlanIssueInput) -> CancelResult`.

Texto do comentário (cada linha só quando se aplica):

```
**software-factory cancelou a execução de {identifier}.**

- Etapas interrompidas: {', '.join(stopped)}     | - Nenhuma etapa estava rodando.
- PR fechada: {closed_pull}
- A PR {merged_pull} já tinha sido mergeada: a branch default **não** foi revertida.
- Branch `factory/{identifier}` apagada.
- Não limpei o repo: {problem}
```

- [ ] **Step 1: Testes de `render_cancel_comment`** (`tests/test_cancellation.py`): `test_full` (stopped + closed + deleted: as três linhas presentes); `test_merged_warns_not_reverted` (contém "**não** foi revertida"); `test_nothing_returns_none`; `test_problem_with_stopped` (contém "Não limpei o repo:" e a linha das etapas).

- [ ] **Step 2: Testes do workflow** (`tests/test_cancel_workflow.py`, padrão de `tests/test_unblock_workflow.py`, activities fake por nome)
  - `test_stops_rolls_back_and_comments`: stop → `["implement-issue-issue-1"]`, resolve → target, rollback → `RollbackResult(closed_pull=url, branch_deleted=True)` → `post_comment` uma vez com o texto renderizado; `token_usage_report` chamado; ordem: stop antes de rollback.
  - `test_nothing_to_undo_posts_no_comment`: stop `[]`, rollback `RollbackResult()` → sem `post_comment` e sem relatório de tokens.
  - `test_repo_problem_still_stops_and_reports`: resolve → `RepoResolution(problem="sem projeto")`, stop `["plan-issue-issue-1"]` → rollback não chamado; um `post_comment` contendo "Não limpei o repo: sem projeto" e **não** contendo "não sabe em qual repo trabalhar"; o workflow termina com sucesso.

- [ ] **Step 3: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_cancellation tests.test_cancel_workflow -v`
Expected: FAIL (`ImportError`)

- [ ] **Step 4: Implementar**
  - `CancelIssueWorkflow` (`@workflow.defn`), nesta ordem: `stop_issue_workflows` (`start_to_close_timeout=15 min`, `heartbeat_timeout=1 min`, `RetryPolicy(maximum_attempts=5)`); `resolve_repo` chamado **direto** (`RESOLVE_TIMEOUT`/`RESOLVE_RETRY` de `repo_resolution.py`, sem `resolve_target`, que comentaria e falharia); com target: `rollback_branch(BranchRequest(identifier, target))` (30 s, 5 tentativas); `render_cancel_comment` → se não for None, `post_comment` com `str(workflow.uuid4())`; com `stopped` não vazio, `publish_token_usage(issue_id)`.
  - Registrar no `worker.py`: `CancelIssueWorkflow` em `workflows`; `CancelActivities(client).stop_issue_workflows` e `github.rollback_branch` em `activities`.

- [ ] **Step 5: Rodar a suíte inteira**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration tests
git commit -m "feat: CancelIssueWorkflow para as etapas e desfaz factory/<ID> (PER-22)"
```

---

### Task 6: Webhook, dispatch e documentação

**Files:**
- Modify: `src/software_factory/orchestration/dispatch.py`
- Modify: `src/software_factory/linear/webhook.py`
- Modify: `CLAUDE.md`, `README.md`
- Test: `tests/test_dispatch.py`, `tests/test_webhook.py`

**Interfaces:**
- Consumes: `should_cancel` (Task 1), `CancelIssueWorkflow`, `CANCEL_WORKFLOW_PREFIX` (Task 5).
- Produces: `dispatch.start_cancel_workflow(client: Any, task_queue: str, issue: PlanIssueInput, context: str = "") -> bool` (False em `WorkflowAlreadyStartedError`), id `f"{CANCEL_WORKFLOW_PREFIX}-{issue.issue_id}"`.

- [ ] **Step 1: Testes que falham**
  - `test_dispatch.test_start_cancel_workflow`: o client fake recebe `id == "cancel-issue-issue-uuid"`; com `WorkflowAlreadyStartedError` devolve False.
  - `test_webhook.test_canceled_starts_cancel_workflow`: `issue_payload("update", [FEATURE], {"stateId": "s-progress"}, state=CANCELED)` → 200 `{"status": "accepted"}` e `start_workflow` chamado com o id `cancel-issue-issue-uuid`.
  - `test_webhook.test_canceled_with_label_added_cancels`: mesmo evento com `{"stateId": ..., "labelIds": []}` → inicia o cancelamento, não o planejamento.
  - `test_webhook.test_canceled_duplicate`: `WorkflowAlreadyStartedError` → `{"status": "duplicate"}`.
  - `test_webhook.test_canceled_temporal_down_is_503`.
  - `test_webhook.test_canceled_without_label_is_ignored`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_dispatch tests.test_webhook -v`
Expected: FAIL

- [ ] **Step 3: Implementar**: `start_cancel_workflow` em `dispatch.py` (mesmo formato de `start_issue_workflow`); no webhook, `should_cancel` vem **antes** de `should_process` e chama `start_cancel_workflow(..., PlanIssueInput` montado de `parse_issue(payload)`, como em `handle_issue`), com 503 no erro.

- [ ] **Step 4: Rodar a suíte inteira**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: PASS

- [ ] **Step 5: Documentar** em `CLAUDE.md`:
  - "Estrutura": `cancellation.py`, `cancel_workflow.py`, `cancel_activities.py`, `rollback_branch` em `github_activities.py`, os métodos novos do `GitHubClient`, `should_cancel` em `events.py`, `start_cancel_workflow` em `dispatch.py`, `RollbackResult`/`CancelResult` em `models.py`.
  - "Webhook do Linear": novo item **Cancelamento (PER-22)** com o gatilho, a ordem de despacho (cancelamento primeiro), o id, a sequência parar → resolver repo → rollback → comentário, a regra da PR mergeada (não reverte), a de não comentar quando não há nada a desfazer, e o `WAIT_CANCELLATION_COMPLETED` nas activities que escrevem no GitHub.
  - Limitação: o cancelamento perdido com o servidor fora **não** é reconciliado; o workflow em andamento ainda para na próxima checagem de status, mas sem rollback.

  E no `README.md`, uma linha no fluxo: mover a issue para Canceled interrompe a fábrica e apaga `factory/<ID>`.

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/dispatch.py src/software_factory/linear/webhook.py tests/test_dispatch.py tests/test_webhook.py CLAUDE.md README.md
git commit -m "feat: webhook inicia o cancelamento ao mover a issue para Canceled (PER-22)"
```

---

## Deploy

As mudanças de `cancellation_type` e o tratamento do cancelamento mudam os comandos dos workflows existentes: fazer o deploy sem nenhum `plan-issue-*`, `implement-issue-*` ou `review-issue-*` rodando (convenção do `CLAUDE.md`).
