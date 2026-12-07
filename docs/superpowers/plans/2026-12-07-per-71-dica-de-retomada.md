# PER-71 · Dica de retomada no Failed: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a execução expandida (`/api/executions`) e o detalhe (`/api/executions/{ref}`) trazem `status_block.retry_hint`, o texto pronto que diz para qual status do Linear mover a issue que falhou.

**Architecture:** a regra fica junto da derivação de estado, em `orchestration/issue_view.py` (função pura `retry_hint(view)`, ao lado de `TRIGGER_STATES`). `ui/assemble._status_block` só chama a função. O caso "etapa desconhecida" passa a existir de verdade: execução sem `FactoryStage` (falhou antes do `publish_start`) que fechou com status `failed`/`timed_out` vira `failed` (hoje cai em `legacy`), e o `IssueView` ganha `published` para a dica saber que a etapa não foi gravada.

**Tech Stack:** Python 3.12, FastAPI, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` (decisão 8) e a issue PER-71 no Linear.

## Global Constraints

- Textos exatos de `retry_hint` (em inglês, como na spec):
  - `plan`: `Move the issue back to To Do to retry.`
  - `implement`: `Move the issue back to In Progress to retry.`
  - `review`: `Move the issue back to In Review to retry.`
  - etapa desconhecida: `Check the run in Temporal before retrying.`
- Em falha (`state == "failed"`), `retry_hint` nunca é `null`. Fora de falha, é `null`.
- O front não monta regra: o texto sai pronto da API.
- Nenhum workflow ou activity muda (só derivação pura e JSON); deploy sem restrição.
- Docs e commits em português; commit `feat: ... (PER-71)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Tasks em paralelo (PER-70, PER-72): não editar `tests/ui_fixtures.py`; em `docs/architecture.md` mexer só nos trechos do contrato da PER-71 (linha da tabela de derivação e o item de `status_block` da API de leitura).

## Review Focus

1. Issue com `state: null` (Temporal fora ou fora da retenção) e evento `failure` no SQLite: `status_block` é `null`, então não há `retry_hint` (o front não mostra o bloco Failed sem estado). Teste no Task 2 (`test_temporal_fora_sem_retry_hint`).
2. Falha antiga seguida de execução nova bem-sucedida (ex.: review falhou, depois replanejou e está rodando): só a execução mais recente decide; `retry_hint` é `null`. Teste no Task 1 (`test_retry_hint_so_da_execucao_mais_recente`).
3. Status `timed_out` sem outcome `failed` também é falha e recebe a dica da etapa. Teste no Task 1 (`test_retry_hint_timed_out`).
4. Execução sem `FactoryStage` ainda rodando ou concluída com sucesso continua `legacy`, sem dica. Teste no Task 1 (`test_legado_sem_falha_continua_legacy`).
5. Execução parada (`paused`/`canceled`/`stopped`) não é falha: `retry_hint` `null` mesmo com `hint.action` `resume`/`restart`. Teste no Task 1 (`test_retry_hint_por_etapa`, caso `paused`).

## Decisões para revisão

1. **Onde o campo fica:** dentro de `status_block` (`status_block.retry_hint`), ao lado de `hint` e `outcome`. `status_block` já vai na linha expandida e no `header` do detalhe (via `full_row`), então uma mudança cobre as duas telas. Quando não há estado (`status_block: null`), também não há dica.
2. **O que é "falha":** `IssueView.state == STATE_FAILED` (outcome `failed`, ou status `failed`/`timed_out`), a mesma regra que já põe o bloco Failed na tela. Um evento `failure` no SQLite sem estado do Temporal não conta: sem estado não há bloco Failed.
3. **Etapa desconhecida:** `publish_start` é o primeiro comando de `_run_tracked` (`orchestration/sessions.py:292`), então a execução que falha antes dele não tem `FactoryStage` (ex.: `timed_out` com o worker fora). Hoje ela cai em `legacy`, e o front nunca mostraria a dica. Decisão: execução sem `FactoryStage` com status `failed`/`timed_out` passa a ser `failed`, `Hint(HINT_RETRY, None)` (sem `move_to`, já que a etapa não foi gravada), e `retry_hint` = texto de etapa desconhecida. O `stage` do `IssueView` continua vindo do id do workflow (stepper igual). Efeito colateral: a taxa de falha dos Projects (`projects._failure_rate`) passa a contar essas execuções, o que é o certo.
4. **Etapa fora do mapa** (não deve acontecer: `stage_execution` só aceita `plan`/`implement`/`review`): cai no texto de etapa desconhecida, para nunca devolver `null` em falha.
5. **Regra em `issue_view.py`, não em `assemble.py`:** o mapa etapa → status do Linear já mora lá (`TRIGGER_STATES`); o texto deriva do mesmo estado. `assemble` continua sem regra.

---

### Task 1: `retry_hint` e o caso de etapa desconhecida em `issue_view`

**Files:**
- Modify: `src/software_factory/orchestration/issue_view.py` (constantes, `IssueView`, `_classify`, `derive_issue_view`, nova `retry_hint`)
- Test: `tests/test_issue_view.py`

**Interfaces:**
- Produces:
  - `RETRY_HINTS: dict[str, str]` (`plan`/`implement`/`review` → texto) e `RETRY_HINT_UNKNOWN: str`.
  - `IssueView.published: bool = True` (copiado de `deciding.published`).
  - `retry_hint(view: IssueView | None) -> str | None`: `None` se `view` é `None` ou `view.state != STATE_FAILED`; `RETRY_HINT_UNKNOWN` se `not view.published` ou etapa fora de `RETRY_HINTS`; senão `RETRY_HINTS[view.stage]`.

- [ ] **Step 1: Escrever os testes que falham** (nova classe `RetryHintTest` em `tests/test_issue_view.py`, importando `retry_hint`, `RETRY_HINTS`, `RETRY_HINT_UNKNOWN`; usa os helpers `execution`/`view`/`at` do arquivo)

```python
class RetryHintTest(unittest.TestCase):
    def test_retry_hint_por_etapa(self):
        cases = [
            ("plan", "Move the issue back to To Do to retry."),
            ("implement", "Move the issue back to In Progress to retry."),
            ("review", "Move the issue back to In Review to retry."),
        ]
        for stage, text in cases:
            with self.subTest(stage=stage):
                self.assertEqual(retry_hint(view(execution(stage, outcome="failed"))), text)
        self.assertIsNone(retry_hint(view(execution("implement", outcome="paused"))))
        self.assertIsNone(retry_hint(view(execution("review", outcome="merged"))))
        self.assertIsNone(retry_hint(view(execution("implement", "running"))))
        self.assertIsNone(retry_hint(None))

    def test_retry_hint_timed_out(self):
        self.assertEqual(retry_hint(view(execution("review", "timed_out"))),
                         "Move the issue back to In Review to retry.")

    def test_retry_hint_etapa_desconhecida(self):
        result = view(execution("plan", "failed", published=False))
        self.assertEqual(result.state, STATE_FAILED)
        self.assertEqual(result.hint, Hint(HINT_RETRY, None))
        self.assertFalse(result.published)
        self.assertEqual(retry_hint(result), "Check the run in Temporal before retrying.")
        self.assertEqual(RETRY_HINT_UNKNOWN, "Check the run in Temporal before retrying.")

    def test_legado_sem_falha_continua_legacy(self):
        for status in ("running", "completed", "canceled"):
            with self.subTest(status=status):
                result = view(execution("implement", status, published=False))
                self.assertEqual(result.state, STATE_LEGACY)
                self.assertIsNone(retry_hint(result))

    def test_retry_hint_so_da_execucao_mais_recente(self):
        result = view(
            execution("review", outcome="failed", started_at=at(8)),
            execution("plan", "running", started_at=at(10)),
        )
        self.assertIsNone(retry_hint(result))
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_issue_view`
Expected: `ImportError` de `retry_hint`.

- [ ] **Step 3: Implementar em `issue_view.py`**

- `RETRY_HINTS` e `RETRY_HINT_UNKNOWN` com os textos das Global Constraints, perto de `TRIGGER_STATES`.
- `IssueView.published: bool = True` (último campo); `derive_issue_view` passa `published=deciding.published`.
- `_classify`: antes do `return STATE_LEGACY`, se `not execution.published and execution.status in _FAILED_STATUSES` → `STATE_FAILED, Hint(HINT_RETRY)`. Só status: sem `FactoryStage` não há `FactoryOutcome`.
- `retry_hint(view)` conforme Interfaces, com docstring curta.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_issue_view`
Expected: OK (inclui o `test_legado` existente, com status `running`).

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/issue_view.py tests/test_issue_view.py
git commit -m "feat: dica de retomada por etapa na derivação do estado (PER-71)"
```

### Task 2: `status_block.retry_hint` na API, testes de rota e docs

**Files:**
- Modify: `src/software_factory/ui/assemble.py` (`_status_block`)
- Modify: `docs/architecture.md` (tabela de derivação da PER-27, perto da linha 840; item da API de leitura da PER-29, perto da linha 870)
- Test: `tests/test_ui_assemble.py`, `tests/test_ui_api.py`

**Interfaces:**
- Consumes: `issue_view.retry_hint(view) -> str | None` (Task 1).
- Produces: chave `retry_hint` em `status_block` (string em falha, `null` fora dela), na linha expandida de `/api/executions` e no `header.status_block` de `/api/executions/{ref}`.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/test_ui_assemble.py`, na `ExpandedJsonTest` (helpers `item`/`issue_run` do próprio arquivo):

```python
    def test_retry_hint_por_etapa(self) -> None:
        for stage, text in [
            ("plan", "Move the issue back to To Do to retry."),
            ("implement", "Move the issue back to In Progress to retry."),
            ("review", "Move the issue back to In Review to retry."),
        ]:
            with self.subTest(stage=stage):
                failed = item("a", [issue_run("a", stage, outcome="failed")])
                self.assertEqual(expanded_json(failed, "u", "n")["status_block"]["retry_hint"], text)

    def test_retry_hint_etapa_desconhecida(self) -> None:
        failed = item("a", [issue_run("a", "plan", status="timed_out", published=False)])
        block = expanded_json(failed, "u", "n")["status_block"]
        self.assertEqual(block["retry_hint"], "Check the run in Temporal before retrying.")
        self.assertEqual(block["hint"], {"action": "retry", "move_to": None})

    def test_retry_hint_null_sem_falha(self) -> None:
        merged = item("a", [issue_run("a", "review", outcome="merged")])
        self.assertIsNone(expanded_json(merged, "u", "n")["status_block"]["retry_hint"])
        running = item("b", [issue_run("b", status="running")])
        self.assertIsNone(expanded_json(running, "u", "n")["status_block"]["retry_hint"])
```

Em `tests/test_ui_api.py`, numa classe nova `RetryHintApiTest(UiApiTestCase)` com fixtures próprias (usa `seed`, `issue_snapshot`, `session_record`, `fake_execution`, `FakeVisibilityClient`, `rpc_error`, `ago` que o arquivo já importa/define; não editar `tests/ui_fixtures.py`). Status `FAILED = WorkflowExecutionStatus.FAILED` e `TIMED_OUT = WorkflowExecutionStatus.TIMED_OUT` como constantes locais da classe/módulo:

```python
class RetryHintApiTest(UiApiTestCase):
    def seed_failed(self, execution) -> None:
        seed(self.db,
             issues=[issue_snapshot("a", "PER-1", "Primeira", now=ago(hours=1).isoformat())],
             sessions=[session_record("s1", "a", recorded_at=ago(hours=1).isoformat())])
        self.temporal = FakeVisibilityClient([execution])

    def test_detalhe_e_lista_trazem_retry_hint(self) -> None:
        self.seed_failed(fake_execution("implement-issue-a", "r1", FAILED, ago(hours=3), ago(hours=2),
                                        stage="implement", outcome="failed"))
        text = "Move the issue back to In Progress to retry."
        self.assertEqual(self.get("/api/executions/PER-1")["header"]["status_block"]["retry_hint"], text)
        (row,) = self.get("/api/executions")["items"]
        self.assertEqual(row["status_block"]["retry_hint"], text)

    def test_detalhe_etapa_desconhecida(self) -> None:
        self.seed_failed(fake_execution("plan-issue-a", "r1", TIMED_OUT, ago(hours=3), ago(hours=2)))
        header = self.get("/api/executions/PER-1")["header"]
        self.assertEqual(header["state"], "failed")
        self.assertEqual(header["status_block"]["retry_hint"], "Check the run in Temporal before retrying.")

    def test_temporal_fora_sem_retry_hint(self) -> None:
        self.seed_failed(fake_execution("implement-issue-a", "r1", FAILED, ago(hours=3), ago(hours=2),
                                        stage="implement", outcome="failed"))
        self.temporal = FakeVisibilityClient(error=rpc_error())
        self.assertIsNone(self.get("/api/executions/PER-1")["header"]["status_block"])
```

O período default de `/api/executions` é `week`; os tempos `ago(hours=...)` ficam dentro dele.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_assemble tests.test_ui_api`
Expected: `KeyError: 'retry_hint'` nos testes novos.

- [ ] **Step 3: Implementar**

Em `assemble._status_block`, adicionar `"retry_hint": retry_hint(view)` (import de `issue_view`). Nada muda em `http_api.py`: o detalhe já recebe `status_block` via `full_row`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_assemble tests.test_ui_api tests.test_issue_view tests.test_ui_projects`
Expected: OK.

- [ ] **Step 5: Atualizar `docs/architecture.md`**

- Tabela de derivação (PER-27): nova linha antes da de `legacy`: `| sem FactoryStage, status failed/timed_out | failed | retry, sem move_to (etapa não gravada) |`; a linha de `legacy` passa a dizer "sem `FactoryStage` (outro status)". Uma frase depois da tabela: `retry_hint(view)` dá o texto de retomada só em `failed` (os quatro textos exatos, com "etapa desconhecida" para execução sem `FactoryStage`), `None` fora disso.
- API de leitura (PER-29): um subitem curto "**Dica de retomada (PER-71):** `status_block.retry_hint` na linha expandida e no `header` do detalhe; texto pronto, nunca `null` com `state: failed`, `null` nos outros estados; sem estado (`status_block: null`) não há dica."

- [ ] **Step 6: Suíte completa**

Run: `PYTHONPATH=src python3 -m tests.parallel`
Expected: todos passam.

- [ ] **Step 7: Commit**

```bash
git add src/software_factory/ui/assemble.py tests/test_ui_assemble.py tests/test_ui_api.py docs/architecture.md
git commit -m "feat: retry_hint no status_block da execução (PER-71)"
```
