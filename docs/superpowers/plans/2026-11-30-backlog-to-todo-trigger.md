# Gatilho do planejamento na entrada em To Do — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uma issue com label de gatilho criada em `Backlog` não é planejada na criação, e passa a ser planejada quando entra em `To Do`.

**Architecture:** Hoje o gatilho do planejamento (`should_process` em `linear/events.py`) só olha
`create` e adição de label, sem olhar o status: uma issue criada em Backlog dispara o
`PlanIssueWorkflow` na hora (que planeja "sem mover" e a joga para `In Progress`), e mover para
`To Do` depois não dispara nada, porque nenhum gatilho observa a entrada em `To Do`. A correção tem
duas partes no webhook: (1) `create`/adição de label com a issue num status de tipo `backlog` ou
`triage` (campo `data.state.type` do payload do Linear) não dispara; (2) a entrada em `To Do`
(`stateId` em `updatedFrom` e `data.state.name == "To Do"`) com label de gatilho dispara o
planejamento. A reconciliação passa a contar a entrada em `To Do` como gatilho do `plan`, para
que um movimento perdido com o servidor fora seja recuperado.

**Tech Stack:** Python 3.12, FastAPI, Temporal (`temporalio`), `unittest`.

**Spec:** pedido do usuário (2026-11-30): "caso uma issue seja criada com o status Backlog, ao
mover para To Do, o fluxo não é executado". Regras atuais em `CLAUDE.md`, seção "Webhook do Linear".

## Global Constraints

- Status comparados por nome sem diferenciar maiúsculas (`STATE_TODO = "To Do"` em `orchestration/models.py`); tipo de status comparado em minúsculas.
- Tipos de status que seguram o planejamento: `NOT_READY_STATE_TYPES = ("backlog", "triage")`.
- Payload sem `data.state` (ou sem `type`) mantém o comportamento atual (planeja na criação/adição de label).
- Ordem de despacho no webhook continua: planejamento > implementação > review.
- Eventos ignorados continuam retornando 200 `{"status": "ignored"}`.
- Testes: `PYTHONPATH=src python3 -m unittest discover -s tests`.

## Review Focus

- Mesmo evento adiciona a label **e** move de Backlog para To Do → deve iniciar **um** `PlanIssueWorkflow` (não dois, não ignorar). Coberto em Task 1 (`test_label_added_and_moved_to_todo`).
- Issue já planejada movida de volta para `To Do` → dispara o planejamento de novo (é o "disparar a etapa de novo"); `commit_plan` falha sem force push se a branch tiver outro conteúdo. Comportamento aceito, documentado na Task 1.
- Entrada em `To Do` sem label de gatilho → ignorada. Coberto em Task 1 (`test_entered_todo_without_label`).
- Label adicionada com a issue em Backlog → ignorada agora, planejada quando entrar em To Do. Coberto em Task 1 (`test_update_adding_label_in_backlog`).
- Issue movida para To Do com o servidor fora, já tendo um run de plano antigo → a reconciliação deve iniciar um novo run, porque o gatilho é a entrada mais recente em To Do. Coberto em Task 2 (`test_plan_trigger_includes_entry_into_todo`).

---

### Task 1: Webhook — segurar Backlog/Triage e disparar na entrada em To Do

**Files:**
- Modify: `src/software_factory/linear/events.py` (`should_process`; `webhook.py` não muda)
- Modify: `tests/payloads.py` (estados de exemplo)
- Test: `tests/test_events.py`, `tests/test_webhook.py`
- Modify: `CLAUDE.md` e `README.md` (seção do gatilho do planejamento)

**Interfaces:**
- Produces: `should_process(payload, trigger_labels) -> bool` com a nova semântica (mesma assinatura; o webhook não muda). Constante `NOT_READY_STATE_TYPES: tuple[str, ...]` em `linear/events.py`.

Semântica final de `should_process` (issue com label de gatilho em `data.labels`):
1. `update` com `stateId` em `updatedFrom` e `data.state.name == "To Do"` → True (reaproveitar `_entered_state(payload, trigger_labels, STATE_TODO)`).
2. Senão, se `data.state.type` (minúsculo) ∈ `NOT_READY_STATE_TYPES` → False.
3. Senão, regra atual: `create` → True; `update` que adicionou label de gatilho → True.

- [ ] **Step 1: Adicionar estados de exemplo em `tests/payloads.py`**

```python
BACKLOG = {"id": "s-backlog", "name": "Backlog", "type": "backlog"}
TRIAGE = {"id": "s-triage", "name": "Triage", "type": "triage"}
TODO = {"id": "s-todo", "name": "To Do", "type": "unstarted"}
```

- [ ] **Step 2: Escrever os testes que falham em `tests/test_events.py` (classe `TestShouldProcess`)**

```python
def test_create_in_backlog_waits(self) -> None:
    self.assertFalse(process(issue_payload(labels=[FEATURE], state=BACKLOG)))

def test_create_in_triage_waits(self) -> None:
    self.assertFalse(process(issue_payload(labels=[FEATURE], state=TRIAGE)))

def test_create_in_todo(self) -> None:
    self.assertTrue(process(issue_payload(labels=[FEATURE], state=TODO)))

def test_update_adding_label_in_backlog(self) -> None:
    payload = issue_payload(
        "update", labels=[FEATURE], updated_from={"labelIds": []}, state=BACKLOG
    )
    self.assertFalse(process(payload))

def test_entered_todo_from_backlog(self) -> None:
    payload = issue_payload(
        "update", labels=[FEATURE], updated_from={"stateId": BACKLOG["id"]}, state=TODO
    )
    self.assertTrue(process(payload))

def test_entered_todo_case_insensitive(self) -> None:
    state = {"id": "s-todo", "name": "to do", "type": "unstarted"}
    payload = issue_payload(
        "update", labels=[BUG], updated_from={"stateId": BACKLOG["id"]}, state=state
    )
    self.assertTrue(process(payload))

def test_entered_todo_without_label(self) -> None:
    payload = issue_payload(
        "update", labels=[DOCS], updated_from={"stateId": BACKLOG["id"]}, state=TODO
    )
    self.assertFalse(process(payload))

def test_todo_without_state_change(self) -> None:
    payload = issue_payload("update", labels=[FEATURE], updated_from={"title": "x"}, state=TODO)
    self.assertFalse(process(payload))

def test_label_added_and_moved_to_todo(self) -> None:
    payload = issue_payload(
        "update",
        labels=[FEATURE],
        updated_from={"labelIds": [], "stateId": BACKLOG["id"]},
        state=TODO,
    )
    self.assertTrue(process(payload))
```

Os testes atuais (payload sem `state`) continuam passando sem mudança.

- [ ] **Step 3: Escrever o teste de webhook que falha em `tests/test_webhook.py`**

```python
def test_entered_todo_starts_plan_workflow(self) -> None:
    payload = issue_payload(
        "update",
        labels=[FEATURE],
        updated_from={"stateId": BACKLOG["id"]},
        state=TODO,
        webhook_timestamp=now_ms(),
    )
    response = self.post(json.dumps(payload).encode())
    self.assertEqual(response.json(), {"status": "accepted"})
    ((args, kwargs),) = self.temporal.started
    self.assertIs(args[0], PlanIssueWorkflow.run)
    self.assertEqual(kwargs["id"], "plan-issue-issue-uuid")

def test_create_in_backlog_is_ignored(self) -> None:
    payload = issue_payload(labels=[FEATURE], state=BACKLOG, webhook_timestamp=now_ms())
    response = self.post(json.dumps(payload).encode())
    self.assertEqual(response.json(), {"status": "ignored"})
    self.assertEqual(self.temporal.started, [])
```

- [ ] **Step 4: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_events tests.test_webhook -v`
Expected: FAIL em `test_create_in_backlog_waits`, `test_create_in_triage_waits`, `test_update_adding_label_in_backlog`, `test_entered_todo_from_backlog`, `test_entered_todo_case_insensitive`, `test_label_added_and_moved_to_todo`, `test_entered_todo_starts_plan_workflow`, `test_create_in_backlog_is_ignored`.

- [ ] **Step 5: Implementar em `src/software_factory/linear/events.py`**

Importar `STATE_TODO` de `orchestration.models`; adicionar `NOT_READY_STATE_TYPES = ("backlog", "triage")`;
em `should_process`, aplicar a semântica 1→2→3 acima (o passo 1 vem antes do 2 porque a issue que
entrou em To Do não está mais em backlog; o passo 2 lê `str((data.get("state") or {}).get("type", "")).lower()`).
Atualizar a docstring: "Issue com label de gatilho que entrou em To Do, ou criada/recebeu a label
fora de Backlog/Triage." O webhook não muda: `should_process` já é avaliado primeiro.

- [ ] **Step 6: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: OK (todos os testes).

- [ ] **Step 7: Atualizar a documentação**

Em `CLAUDE.md`, seção "Webhook do Linear", substituir o bullet "Gatilho do planejamento" por:
> Gatilho do planejamento: issue com label `Feature` ou `Bug` (case-insensitive) que (a) entrou em
> `To Do` (`update` com `stateId` em `updatedFrom` e `data.state.name == "To Do"`), ou (b) foi
> criada com a label, ou recebeu a label (`updatedFrom.labelIds`), fora de status do tipo `backlog`
> ou `triage` (`data.state.type`). Issue em Backlog espera: é planejada quando entra em `To Do`.
> Mover de volta para `To Do` dispara o planejamento de novo.

Mesmo ajuste no README, onde ele descreve o gatilho do planejamento (procure por "labelIds" / "Feature").

- [ ] **Step 8: Commit**

```bash
git add src/software_factory/linear/events.py tests/payloads.py tests/test_events.py tests/test_webhook.py CLAUDE.md README.md
git commit -m "fix: issue criada em Backlog é planejada ao entrar em To Do"
```

---

### Task 2: Reconciliação — entrada em To Do conta como gatilho do plano

**Files:**
- Modify: `src/software_factory/orchestration/reconcile.py` (`trigger_time`)
- Test: `tests/test_reconcile.py`
- Modify: `CLAUDE.md` (bullet "Reconciliação no startup")

**Interfaces:**
- Consumes: nada da Task 1.
- Produces: `trigger_time(node, kind, trigger_label_ids) -> str` — para `KIND_PLAN`, candidatos = `createdAt` + entradas do `history` que adicionaram label de gatilho + entradas com `toState.name` == `to do` (minúsculo). A query de `reconcile_activities.py` já traz `toState { name }`; não muda.

- [ ] **Step 1: Escrever o teste que falha em `tests/test_reconcile.py`**

```python
def test_plan_trigger_includes_entry_into_todo(self) -> None:
    history = [
        entry("2026-11-15T10:00:00.000Z", added=["label-feature"]),
        entry("2026-11-16T09:00:00.000Z", to_state="To Do"),
        entry("2026-11-16T08:00:00.000Z", to_state="Backlog"),
    ]
    pending = pending_issue(node("To Do", [FEATURE], history=history), TRIGGERS)
    self.assertEqual(pending.kind, "plan")
    self.assertEqual(pending.triggered_at, "2026-11-16T09:00:00.000Z")
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_reconcile -v`
Expected: FAIL — `triggered_at` é `2026-11-15T10:00:00.000Z`.

- [ ] **Step 3: Implementar em `trigger_time`**

No ramo `KIND_PLAN`, incluir também as entradas cujo `toState.name` (minúsculo) é `STATE_BY_KIND[KIND_PLAN]`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests`
Expected: OK.

- [ ] **Step 5: Atualizar `CLAUDE.md`**

No bullet "Reconciliação no startup", trocar "`To Do` = o mais recente entre `createdAt` e a adição de
label de gatilho no `history`" por "`To Do` = o mais recente entre `createdAt`, a adição de label de
gatilho e a entrada em `To Do` no `history`".

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/orchestration/reconcile.py tests/test_reconcile.py CLAUDE.md
git commit -m "fix: reconciliação conta a entrada em To Do como gatilho do planejamento"
```
