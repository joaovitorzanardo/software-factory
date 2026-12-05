# PER-29 parte 1: API de leitura da UI (base, header, saúde, Overview, Executions, detalhe, sessão) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rotas `GET /api/...` só leitura que juntam o SQLite e o visibility do Temporal para as telas header, saúde, Overview, Executions, detalhe da execução e sessão/log.

**Architecture:** Pacote novo `software_factory/ui/`. `reads.py` faz consultas SQL por `connect_readonly`, `temporal_reads.py` lista as execuções de etapa no visibility, `collect.py` junta as duas fontes, `assemble.py` (puro) filtra, pagina e monta o JSON, e `http_api.py` tem o router `/api` atrás do Bearer `FACTORY_API_TOKEN`. Para a lista, a abordagem B do design: tudo do período em memória, com o estado derivado por `issue_view.derive_issue_view`.

**Tech Stack:** Python 3.12, FastAPI, `temporalio` (client), `sqlite3`, `unittest` + `fastapi.testclient`.

**Spec:** `docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-design.md` (leia antes de cada task; este plano não repete as regras de negócio que estão lá).

## Global Constraints

- Nenhuma dependência nova. GitHub/Linear não são chamados neste plano.
- Toda leitura de SQLite da UI usa `storage.connect_readonly`. Nunca instancie `TokenStore`, `MetadataStore`, `EventStore`, `LogStore` ou `WebhookStore` para ler, porque os construtores criam tabelas. Exceção: `WebhookStore.last_received()`, que já é só leitura.
- Banco ausente (`DatabaseMissing`), tabela ausente ou coluna ausente (banco antigo) = sem dados, nunca 500.
- Toda rota fica atrás do Bearer de `FACTORY_API_TOKEN`, com o mesmo mecanismo da `/api/providers`. Sem token, o router não é montado.
- Tokens no JSON sempre como `{"input", "output", "cache_write", "cache_read", "total", "cost_usd"}`. `cost_usd` é `null` quando nenhuma sessão tem custo, e a soma usa só os custos conhecidos.
- Horas em ISO 8601 UTC; durações em segundos (`float`); chaves em snake_case.
- Temporal com erro numa requisição: a rota responde 200 com os dados do SQLite, `state: null` e `"temporal_available": false`. Na subida, nada muda (o lifespan continua exigindo o Temporal).
- O log bruto (`raw_path`) nunca sai pela API.
- Nenhum workflow ou activity muda, então não há deploy coordenado.
- Durante a task, rode só os módulos afetados (`PYTHONPATH=src python3 -m unittest tests.test_<modulo>`). A suíte completa (`PYTHONPATH=src python3 -m tests.parallel`) roda só na Task 8.
- Commits: `<tipo>: <descrição> (PER-29)`, em português, terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Workspace novo (banco ausente):** todas as rotas respondem 200 com listas vazias e zeros; o detalhe e a sessão respondem 404. Teste em cada task de rota (`test_*_sem_banco`).
2. **Temporal falhando no meio da requisição** (`RPCError` ou timeout em `list_workflows`): 200 com `temporal_available: false`, nunca 500. Testes nas Tasks 4, 5 e 6.
3. **Issue sem linha em `issues`** (só `sessions`/`events`, sem backfill): aparece com `identifier = issue_id` e título `null`, e o detalhe a acha pelo `issue_id`. Testes nas Tasks 4 e 6.
4. **`log_path` fora do `log_dir`, ou arquivo apagado:** a rota do log devolve 404 (fora) ou `lines: []`, `done: true` (apagado), sem 500. Teste na Task 7.
5. **Sessões Codex sem custo misturadas com sessões que têm custo:** o custo é a soma dos conhecidos; com todos nulos, `null` (não `0`). Teste na Task 3.

Parâmetros inválidos (`page=0`, `page_size=101`, `period=range` sem `from`, `state` desconhecido) respondem 422. Teste na Task 4.

---

### Task 1: base (auth comum, router `/api`, header e saúde)

**Files:**
- Create: `src/software_factory/http_auth.py`, `src/software_factory/ui/__init__.py`, `src/software_factory/ui/reads.py`, `src/software_factory/ui/temporal_reads.py`, `src/software_factory/ui/http_api.py`
- Modify: `src/software_factory/providers/http_api.py:224-232` (usa o helper), `src/software_factory/api.py` (monta o router), `src/software_factory/config.py` (`temporal_ui_url`)
- Test: `tests/test_ui_reads.py`, `tests/test_ui_api.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `http_auth.bearer_dependency(token: str) -> Callable[[Request], None]`: levanta `HTTPException(401, headers={"WWW-Authenticate": "Bearer"})`, usando `hmac.compare_digest` (o código que hoje está em `providers/http_api.build_router`).
  - `Settings.temporal_ui_url: str = "http://localhost:8233"`, lido de `TEMPORAL_UI_URL`.
  - `ui.reads.readonly(path: str) -> ContextManager[sqlite3.Connection | None]`: `None` em `DatabaseMissing`; `row_factory = sqlite3.Row`; fecha no fim.
  - `ui.reads.tables(conn) -> set[str]`, `ui.reads.columns(conn, table: str) -> set[str]`.
  - `ui.reads.tokens_json(tokens: TokenCounts, cost_usd: float | None) -> dict`.
  - `ui.reads.latest_window(conn, provider: str, now: datetime) -> WindowSample | None`: mesma regra do `TokenStore.latest_window`.
  - `ui.reads.workspace_counts(conn) -> tuple[int, int]`: `(projetos, sessões)`; tabela ausente conta 0.
  - `ui.temporal_reads.ping(client, timeout_s: float = 3.0) -> bool`: `count_workflows` com `asyncio.wait_for`; qualquer exceção → `False`.
  - `ui.http_api.UiBackend` (dataclass): `db_path: str`, `log_dir: str`, `temporal_ui_url: str`, `webhook_store: WebhookStore`, `clock: Callable[[], datetime] = lambda: datetime.now(UTC)`. O client do Temporal **não** fica no backend: é lido de `request.app.state.temporal` a cada requisição, porque o lifespan o cria depois de `create_app`.
  - `ui.http_api.build_router(token: str, backend: UiBackend) -> APIRouter` com `prefix="/api"`.
  - `create_app(..., ui_backend: UiBackend | None = None)`: com `settings.api_token`, monta o router (o default vem dos `settings` e do `webhook_store` do app).

- [ ] **Step 1: Escrever os testes que falham.**
  - `test_config`: `TEMPORAL_UI_URL` ausente → `"http://localhost:8233"`; definida → o valor.
  - `test_ui_reads.WindowTest`:
    - `test_banco_ausente`: `readonly(<caminho inexistente>)` entrega `None` e não cria o arquivo.
    - `test_janela_atual`: duas sessões gravadas com `TokenStore(tmp).record(...)`, janelas `resets_at` 1000 (`last` 0.4) e 2000 (`last` 0.85) → `latest_window(conn, "claude", now=epoch 1500)` devolve `resets_at == 2000` e `last == 0.85`.
    - `test_janela_virada`: `now=epoch 2000` → `None`.
    - `test_workspace_counts`: banco só com `sessions` (sem `projects`) → `(0, n)`.
  - `test_ui_api` (um helper `client(token=TOKEN, **backend_kwargs)` que monta `create_app(Settings(linear_webhook_secret="s", api_token=token), temporal_client=FakeVisibilityClient(), ui_backend=UiBackend(...))`; o `FakeVisibilityClient` mínimo, com `count_workflows` e `list_workflows` vazios, vai para `tests/ui_fixtures.py`):
    - `test_sem_token_401`: `GET /api/header` sem `Authorization` → 401.
    - `test_sem_token_configurado_rotas_nao_existem`: `api_token=None` → `GET /api/header` → 404.
    - `test_header`: com a janela de 0.85 → `{"window": {"utilization": 0.85, "resets_at": <iso>, "alert": true}}`; sem amostra → `{"window": null}`.
    - `test_health`: Temporal ok, webhook há 1 h, 1 projeto → `{"temporal": "ok", "linear_webhook": {"last_received_at": <iso>, "recent": true}, "workspace": {"projects": 1, "new": false}}`.
    - `test_health_sem_banco`: `{"temporal": "ok", "linear_webhook": {"last_received_at": null, "recent": false}, "workspace": {"projects": 0, "new": true}}`.
    - `test_health_temporal_fora`: `count_workflows` levanta `RPCError` → `"temporal": "unreachable"`.
    - `test_webhook_continua_sem_auth`: `POST /webhooks/linear` sem Bearer não responde 401.
  - Os testes de `tests/test_providers_api.py` continuam passando sem mudança (garante a extração do helper).

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_reads tests.test_ui_api tests.test_config`. Esperado: `ModuleNotFoundError: software_factory.ui`.

- [ ] **Step 3: Implementar** as interfaces acima. Em `/api/health`, `recent` = `last_received_at` dentro das últimas 24 h segundo o `clock`; `new` = `projects == 0 and sessions == 0`. As rotas que chamam o Temporal são `async` e levam o SQLite para `asyncio.to_thread`.

- [ ] **Step 4: Rodar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_reads tests.test_ui_api tests.test_config tests.test_providers_api tests.test_api_startup`. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: base da API de leitura da UI, header e saúde (PER-29)`.

---

### Task 2: execuções de etapa no visibility

**Files:**
- Modify: `src/software_factory/ui/temporal_reads.py`, `tests/ui_fixtures.py`
- Test: `tests/test_ui_temporal_reads.py`

**Interfaces:**
- Consumes: `issue_view.stage_execution`, `StageExecution`; `token_usage.stage_for_workflow`; `dispatch.issue_workflow_id`, `KIND_PLAN/IMPLEMENT/REVIEW`.
- Produces:
  - `STAGE_WORKFLOW_TYPES: tuple[str, ...] = (PlanIssueWorkflow.__name__, ImplementIssueWorkflow.__name__, ReviewIssueWorkflow.__name__)`.
  - `@dataclass(frozen=True) IssueRun(issue_id: str, workflow_id: str, run_id: str, execution: StageExecution)`.
  - `@dataclass(frozen=True) RunListing(runs: dict[str, list[IssueRun]], truncated: bool)`: runs de cada issue em ordem de `started_at`.
  - `class TemporalUnavailable(Exception)`.
  - `async list_issue_runs(client, since: datetime, cap: int = 5000, batch: int = 50) -> RunListing`: duas consultas, como no design. A 1ª escolhe as issues: `WorkflowType IN (...) AND (StartTime >= ... OR CloseTime >= ... OR ExecutionStatus = 'Running' OR FactoryOutcome = 'blocked')`. A 2ª traz todas as execuções delas, por `WorkflowId IN (...)` em lotes de `batch` issues.
  - `async runs_for_issue(client, issue_id: str) -> list[IssueRun]`: só a 2ª consulta, para uma issue.
  - Toda exceção do client (`RPCError`, `asyncio.TimeoutError`, `RuntimeError` de conexão) vira `TemporalUnavailable`.
  - `tests/ui_fixtures.py`: `FakeVisibilityClient(executions: list, error: Exception | None = None)`. Expõe `list_workflows(query)` (um iterador assíncrono que guarda a query em `self.queries` e filtra por `WorkflowId IN` com parse simples dos ids entre aspas; a 1ª consulta devolve tudo), `count_workflows(query)` e `namespace = "default"`. Também `fake_execution(workflow_id, run_id, status, start, close=None, **attrs)`, um `SimpleNamespace` com `typed_search_attributes`, no formato de `tests/test_issue_view.py`.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_ui_temporal_reads.py`:
  - `test_agrupa_por_issue_e_ordena`: 3 execuções de duas issues → `runs` com duas chaves e cada lista em ordem de `started_at`.
  - `test_historico_completo`: a issue `X` tem um plan de 30 dias atrás e um implement rodando. O fake devolve só o implement na 1ª consulta e os dois na 2ª. `runs["X"]` tem 2 itens, e a 2ª query contém `'plan-issue-X'`, `'implement-issue-X'` e `'review-issue-X'`.
  - `test_primeira_query`: contém `FactoryOutcome = 'blocked'`, `ExecutionStatus = 'Running'`, os três nomes de `STAGE_WORKFLOW_TYPES` e `since` no formato `%Y-%m-%dT%H:%M:%SZ`.
  - `test_ignora_id_que_nao_e_de_etapa`: `cancel-issue-X` não entra.
  - `test_lotes`: 120 issues, `batch=50` → 3 consultas de histórico.
  - `test_teto`: `cap=2` com 3 execuções → `truncated is True` e no máximo 2 runs.
  - `test_erro_vira_temporal_unavailable`: `error=RPCError(...)` → `TemporalUnavailable`.
  - `test_aspas_no_id_escapadas`: um id com `'` não quebra a query (aspas dobradas).

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_temporal_reads`. Esperado: `ImportError`.

- [ ] **Step 3: Implementar.** O `issue_id` vem de `stage_for_workflow(execution.id)`; descarte quando for `None` ou quando `stage_execution` devolver `None`.

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: lista as execuções de etapa das issues no visibility (PER-29)`.

---

### Task 3: leituras das issues no SQLite

**Files:**
- Modify: `src/software_factory/orchestration/token_store.py` (expõe a agregação), `src/software_factory/ui/reads.py`, `tests/ui_fixtures.py`
- Test: `tests/test_ui_reads.py`, `tests/test_token_store.py`

**Interfaces:**
- Consumes: `readonly`, `tables`, `columns` (Task 1).
- Produces:
  - Em `token_store.py`: `_Row` → `SessionRow` e `_aggregate` → `aggregate_sessions(rows: list[SessionRow]) -> StageUsage`, públicos e sem mudança de comportamento (o `TokenStore` passa a usá-los pelo nome novo).
  - `@dataclass(frozen=True) IssueRow`: `issue_id`, `identifier`, `title: str | None`, `url`, `project_id`, `project_name`, `type`, `epic_identifier`, `epic_title`, `repo`, `default_branch` (de `projects`), `branch`, `started_at`, `finished_at`, `pr_number`, `pr_url`, `pr_state`, `updated_at`. Todos `str | None`, menos `issue_id`/`identifier: str` e `pr_number: int | None`.
  - `load_issues(conn, issue_ids: Iterable[str] | None = None) -> dict[str, IssueRow]`. Uma issue presente só em `sessions`/`events`/`session_logs` entra como `IssueRow(issue_id, identifier=issue_id, title=None, ...)`; com `issue_ids`, só essas.
  - `find_issue(conn, ref: str) -> IssueRow | None`: `identifier` sem diferenciar maiúsculas, senão `issue_id`, senão um id que aparece em `sessions`/`events`.
  - `search_issues(conn, q: str, limit: int = 10) -> list[IssueRow]`: `identifier LIKE q%` ou `title LIKE %q%`, sem diferenciar maiúsculas, `updated_at` decrescente. O `q` escapa `%` e `_`.
  - `@dataclass(frozen=True) UsageRow(usage: IssueUsage, sessions_by_provider: dict[str, int], fix_attempts: int, rounds: dict[str, int], last_at: str | None)`. `fix_attempts` conta `activity IN ('implement_fix', 'implement_review_fix')`; `rounds` é o maior `round` por etapa (só as etapas com `round` não nulo); `last_at` é o maior `recorded_at`.
  - `load_usage(conn, issue_ids: Iterable[str] | None = None) -> dict[str, UsageRow]`: as janelas de `session_windows` entram nas `shares` (regra do `session_share`).
  - `open_questions(conn) -> list[dict]`: linhas de `events` (`kind='question'`, `closed_at` nulo), mais antigas primeiro, com `files` decodificado.
  - `last_event(conn, kind: str) -> dict[str, dict]`: o evento mais recente do tipo, por `issue_id`.
  - `last_tests(conn) -> dict[str, dict]`: a linha mais recente de `test_runs` por `issue_id` (por `started_at`).
  - `activity_times(conn) -> dict[str, str]`: o maior entre `session_logs.started_at`/`finished_at` e `test_runs.started_at`/`finished_at`, por issue.
  - `merges_between(conn, start: str, end: str) -> int`: `issue_merges.recorded_at` em `[start, end)`. Uma issue sem linha em `issue_merges` cai em `issues.finished_at` com `pr_state='merged'`, sem contar duas vezes.
  - `cost_between(conn, start: str, end: str) -> tuple[TokenCounts, float | None]`: `sessions.recorded_at` em `[start, end)`.
  - `tests/ui_fixtures.py`: `seed(path, *, issues=(), sessions=(), events=(), tests=(), logs=())`, que usa os stores de escrita para montar o banco de fixture (só nos testes). Também os construtores curtos `issue_snapshot(...)`, `session_record(...)` e `question_event(...)`, com defaults.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_ui_reads.py` (`IssueReadsTest`, `UsageReadsTest`, `EventReadsTest`):
  - `test_issue_sem_metadado`: só uma sessão de `abc` → `load_issues(conn)["abc"].identifier == "abc"` e `title is None`.
  - `test_issue_com_projeto`: `project_name` e `default_branch` vêm de `projects`.
  - `test_find_issue`: `find_issue(conn, "per-7")` acha `PER-7`; `find_issue(conn, "abc")` acha pelo `issue_id`; `"nada"` → `None`.
  - `test_search`: `"PER-1"` acha `PER-1` e `PER-12`; `"login"` acha pelo título; `"%"` não casa tudo.
  - `test_custo_codex_misturado`: sessões com custo 0.5, `None` e 0.25 → `usage.total.cost_usd == 0.75`; só `None` → `None`.
  - `test_fix_attempts_por_activity`: `implement_fix` ×2 + `implement_review_fix` ×1 com `session_kind` nulo → `3`.
  - `test_sessions_by_provider_e_rounds`: 2 claude + 1 codex → `{"claude": 2, "codex": 1}`; implement com `round` 1 e 3 → `rounds == {"implement": 3}`.
  - `test_open_questions_e_last_event`: uma pergunta aberta e uma fechada → `open_questions` devolve 1; com duas falhas, `last_event(conn, "failure")` devolve a mais recente.
  - `test_last_tests_e_activity_times`: dois `test_runs` → o mais recente; `activity_times` pega o maior `finished_at`.
  - `test_merges_e_custo_na_janela`: o merge e a sessão fora de `[start, end)` não contam.
  - `test_banco_antigo`: um banco com `sessions` sem `session_kind`/`round` e sem `events`, `test_runs`, `session_logs` e `issue_merges` (criado à mão com o DDL da v3) → todas as funções respondem sem exceção.
  - Em `tests/test_token_store.py`, os testes atuais passam sem mudança.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_reads tests.test_token_store`. Esperado: `ImportError` dos nomes novos.

- [ ] **Step 3: Implementar.** Toda função checa `tables()`/`columns()` antes de consultar e devolve vazio/zero quando falta algo; `conn is None` também devolve vazio.

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: leituras só leitura das issues, uso e eventos para a UI (PER-29)`.

---

### Task 4: lista de Executions e busca

**Files:**
- Create: `src/software_factory/ui/collect.py`, `src/software_factory/ui/assemble.py`
- Modify: `src/software_factory/ui/http_api.py`
- Test: `tests/test_ui_assemble.py`, `tests/test_ui_api.py`

**Interfaces:**
- Consumes: Tasks 1–3; `issue_view.derive_issue_view`, `IssueView`, `STATE_*`.
- Produces:
  - `assemble.IssueItem` (dataclass): `issue_id`, `issue: IssueRow`, `view: IssueView | None`, `usage: UsageRow | None`, `runs: list[IssueRun]`, `updated_at: datetime | None`, `question: dict | None`, `failure: dict | None`, `last_test: dict | None`.
  - `assemble.build_items(issues, usage, runs: dict[str, list[IssueRun]], activity: dict[str, str], questions: list[dict], failures: dict[str, dict], tests: dict[str, dict], now: datetime) -> list[IssueItem]`. Une os `issue_id` de todas as fontes. `view` sai de `derive_issue_view([r.execution for r in runs])`, ou `None` sem runs. `updated_at` é o maior entre o início/fechamento dos runs, `usage.last_at`, `activity`, `issue.updated_at` e `question.created_at`.
  - `assemble.parse_period(period: str, from_: str | None, to: str | None, now: datetime) -> tuple[datetime, datetime]`: `today` = 00:00 UTC de hoje até `now`; `week` = `now - 7d`; `14d` = `now - 14d`; `range` = `from` 00:00 até `to` 23:59:59.999 (datas `YYYY-MM-DD`, UTC). Levanta `ValueError` para valor inválido ou `range` incompleto.
  - `assemble.select(items, start, end, states: frozenset[str] | None, type_: str | None) -> list[IssueItem]`: filtra por `updated_at` dentro do período, estado e tipo (sem diferenciar maiúsculas), ordenado por `updated_at` decrescente. Com `states`, um item com `view is None` sai.
  - `assemble.paginate(items, page: int, page_size: int) -> list[IssueItem]`.
  - `assemble.row_json(item, now) -> dict`: `identifier`, `issue_id`, `title`, `url`, `project` (`{"id", "name"}` ou `null`), `type`, `state`, `stage`, `steps` (`[{"stage", "status", "duration_s", "attempt", "attempt_limit"}]`; sem view, as 4 etapas `not_started`), `tokens`, `updated_at`.
  - `assemble.expanded_json(item, temporal_ui_url: str, namespace: str) -> dict`:
    - `stages` (por etapa: `tokens` e `round`).
    - `status_block` (`hint: {"action", "move_to"}`, `waiting_reason`, `outcome`, `activity` só com o estado `running`/`waiting`, `temporal_status`).
    - `question` (`text`, `reason`, `created_at`, `expires_at`, `comment_id`) e `failure` (`text`, `created_at`).
    - `branch`; `last_test` (`status`, `failing_count`, `failure_summary`, `finished_at`); `pr` (`number`, `url`, `state`).
    - `links` (`linear`, `pr`, `compare` = `https://github.com/<repo>/compare/<default_branch>...<branch>` só com os três, `temporal` = `<ui>/namespaces/<ns>/workflows/<workflow_id do run mais recente>`).
  - `collect.Collected(items: list[IssueItem], temporal_available: bool, truncated: bool)`.
  - `async collect.collect(db_path: str, temporal, since: datetime, now: datetime) -> Collected`: chama `list_issue_runs`. Com `TemporalUnavailable`, segue com `runs = {}` e `temporal_available=False`. As leituras SQLite rodam num só `asyncio.to_thread`.
  - Rota `GET /api/executions` com `state: list[str] | None = Query(None)`, `type`, `period="week"`, `from`, `to`, `page: int = Query(1, ge=1)` e `page_size: int = Query(25, ge=1, le=100)`. Resposta: `{"items": [row_json | expanded_json], "total", "page", "page_size", "temporal_available", "truncated"}`. `state` fora de `{STATE_*}` e `ValueError` do período → 422.
  - Rota `GET /api/search?q=` (`q` com `min_length=1`): `{"items": [{"identifier", "title", "project", "state"}]}`. O estado sai de `runs_for_issue` por item; se o Temporal falhar, `state: null`.

- [ ] **Step 1: Escrever os testes que falham.**
  - `test_ui_assemble`:
    - `test_parse_period` (os quatro valores com um `now` fixo; `range` sem `to` → `ValueError`).
    - `test_updated_at_maior_fonte`.
    - `test_select_filtra_estado_tipo_e_periodo`.
    - `test_select_sem_view_sai_com_filtro_de_estado`.
    - `test_paginate` (25 itens, `page=2`, `page_size=10` → itens 11–20).
    - `test_row_sem_view_steps_not_started`.
    - `test_links_compare_so_com_repo_e_branch`.
    - `test_link_temporal_run_mais_recente`.
    - `test_activity_so_rodando`: um `failed` com `activity` publicada → `status_block.activity is None`.
  - `test_ui_api.ExecutionsTest`:
    - `test_lista`: duas issues com sessões e runs → `total == 2`, a mais recente primeiro, `tokens.cost_usd` presente.
    - `test_filtro_failed`.
    - `test_temporal_fora`: `list_workflows` levanta → 200, `temporal_available is False`, `state is None`.
    - `test_issue_sem_metadado_aparece`: `identifier == issue_id`.
    - `test_issue_fora_da_retencao`: só SQLite → `state is None`.
    - `test_parametros_invalidos`: `page=0`, `page_size=101`, `period=range` sem `from`, `state=xyz` → 422.
    - `test_sem_banco`: `items == []`, `total == 0`.
    - `test_search`: o estado vem quando há runs; com o Temporal fora, `state: null`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_assemble tests.test_ui_api`. Esperado: `ImportError`/404.

- [ ] **Step 3: Implementar** as interfaces. O `namespace` do link vem de `temporal.namespace`.

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: lista de execuções e busca de issues na API da UI (PER-29)`.

---

### Task 5: Overview

**Files:**
- Modify: `src/software_factory/ui/assemble.py`, `src/software_factory/ui/http_api.py`
- Test: `tests/test_ui_assemble.py`, `tests/test_ui_api.py`

**Interfaces:**
- Consumes: `collect`, `row_json`, `merges_between`, `cost_between`, `open_questions`, `stage_for_workflow`.
- Produces:
  - `assemble.active_between(runs: dict[str, list[IssueRun]], start: datetime, end: datetime) -> int`: issues com algum run em que `started_at < end` e (`closed_at is None` ou `closed_at >= start`).
  - `assemble.needs_you_json(questions: list[dict], issues: dict[str, IssueRow]) -> list[dict]`: `identifier`, `title`, `reason`, `text`, `stage` (de `stage_for_workflow(workflow_id)`), `waiting_since`, `expires_at`, `merge_approval` (`reason == "sensitive_merge"`), `files` e `comment_id`, mais antigas primeiro.
  - Rota `GET /api/overview` → `{"needs_you": [...], "cards": {"active_issues": {"current", "previous"}, "merges": {"current", "previous"}, "cost": {"current": tokens_json, "previous": tokens_json}}, "active": [row_json + expanded_json], "temporal_available", "truncated"}`. Janela corrente `[now-7d, now)`; anterior `[now-14d, now-7d)`. Usa `collect(since=now-14d)`. `active` = itens no estado `running`, `waiting` ou `queued`, por `updated_at` decrescente.

- [ ] **Step 1: Escrever os testes que falham.**
  - `test_ui_assemble`:
    - `test_active_between`: um run que fechou antes da janela não conta; um rodando conta; um que abriu antes e fechou dentro conta.
    - `test_needs_you_merge_approval_e_etapa`: `workflow_id` `review-issue-x` → `stage == "review"`.
  - `test_ui_api.OverviewTest`:
    - `test_cards_semana_contra_anterior`: merges 2 vs 1 e custo 1.5 vs 0.5, com fixtures de datas fixas pelo `clock`.
    - `test_needs_you`.
    - `test_active_inclui_queued_antigo`: o run `blocked` de 20 dias atrás aparece em `active`, porque a 1ª consulta traz `FactoryOutcome = 'blocked'`. O fake devolve esse run.
    - `test_temporal_fora`: os cards de merge e custo vêm; `active_issues` = `{"current": null, "previous": null}`; `active == []`.
    - `test_sem_banco`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_assemble tests.test_ui_api`.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: Overview na API da UI (PER-29)`.

---

### Task 6: detalhe da execução

**Files:**
- Modify: `src/software_factory/ui/reads.py`, `src/software_factory/ui/assemble.py`, `src/software_factory/ui/http_api.py`
- Test: `tests/test_ui_reads.py`, `tests/test_ui_assemble.py`, `tests/test_ui_api.py`

**Interfaces:**
- Consumes: `find_issue`, `load_usage`, `runs_for_issue`, `build_items`, `expanded_json`.
- Produces:
  - `reads.session_nodes(conn, issue_id: str) -> list[dict]`: a união por `key` de `sessions` e `session_logs`. Campos: `key`, `stage`, `workflow_id`, `run_id`, `activity`, `kind` (`session_kind`), `round`, `provider`, `model`, `started_at` (de `session_logs`, senão `recorded_at`), `finished_at`, `status` (de `session_logs`; sem linha lá, `completed` se `complete=1`, senão `null`), `error`, `tokens` (`TokenCounts` ou `None`), `cost_usd`, `has_log` (`log_path` não nulo).
  - `reads.test_nodes(conn, issue_id: str) -> list[dict]`: linhas de `test_runs` com `kind = "run_tests"`.
  - `assemble.run_tree(runs: list[IssueRun], sessions: list[dict], tests: list[dict], now: datetime) -> list[dict]`. Uma entrada por etapa com algo, na ordem de `STAGE_ORDER`: `{"stage", "runs": [{"attempt": 1.., "workflow_id", "run_id", "status", "started_at", "duration_s", "sessions": [...]}]}`.
    - Sessões e testes vão para o run de mesmo `(workflow_id, run_id)`, ordenados por `started_at`.
    - Um `(workflow_id, run_id)` sem run do visibility vira um run sintético: `status: null`, início = a 1ª sessão.
    - Cada nó de sessão: `key`, `kind`, `activity`, `round`, `provider`, `model`, `started_at`, `duration_s`, `status`, `error`, `has_log`. Sessões de IA também trazem `tokens`; testes trazem `exit_code`, `failing_count` e `failure_summary`.
  - `assemble.detail_cards(item: IssueItem, sessions: list[dict], now: datetime) -> dict`:
    - `total_time_s`: do 1º início (runs ou sessões) até o último fechamento, ou até `now` se rodando.
    - `tokens`: `tokens_json` + `cache_read_pct` = cache read ÷ (input + cache write + cache read), `null` com denominador 0.
    - `cost`: `{"cost_usd", "sessions_by_provider"}`.
    - `window_share`: `[{"provider", "share"}]` de `usage.total.shares`, ou `null` sem amostra.
    - `fix_attempts`.
  - Rota `GET /api/executions/{ref}` → `{"header": {...}, "cards": {...}, "runs": [...], "temporal_available"}`, 404 quando `find_issue` não acha. `header` = `row_json` + `expanded_json` + `epic` (`{"identifier", "title"}` ou `null`), `started_at` (`issue.started_at`, senão o 1º run) e `running_for_s` (só com `running`/`waiting`: `now - view.since`).

- [ ] **Step 1: Escrever os testes que falham.**
  - `test_ui_reads`:
    - `test_session_nodes_une_tabelas`: sessão só em `sessions` (antes da PER-25) → `has_log False`, `status "completed"`; sessão só em `session_logs`, ainda `running` → `tokens None`.
    - `test_test_nodes`.
  - `test_ui_assemble`:
    - `test_run_tree_numera_tentativas` (dois runs de implement → `attempt` 1 e 2, em ordem de início).
    - `test_run_tree_run_sintetico`.
    - `test_run_tree_run_sem_sessao_aparece`.
    - `test_cards_cache_read_pct`: input 100, cache write 100, cache read 800 → `0.8`.
    - `test_cards_window_share_null_sem_amostra`.
  - `test_ui_api.DetailTest`:
    - `test_detalhe_por_identifier`.
    - `test_detalhe_por_issue_id_sem_metadado`.
    - `test_404`.
    - `test_temporal_fora`: os runs saem só das sessões (sintéticos) e `temporal_available False`.
    - `test_sem_banco_404`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_ui_reads tests.test_ui_assemble tests.test_ui_api`.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: detalhe da execução com a árvore de runs e sessões (PER-29)`.

---

### Task 7: sessão, log por cursor e download

**Files:**
- Modify: `src/software_factory/orchestration/log_reader.py`, `src/software_factory/ui/reads.py`, `src/software_factory/ui/http_api.py`
- Test: `tests/test_log_reader.py`, `tests/test_ui_reads.py`, `tests/test_ui_api.py`

**Interfaces:**
- Consumes: `read_log`, `readonly`, `load_issues`.
- Produces:
  - `read_log(log_dir, path, offset=0, limit: int | None = None) -> LogChunk`: com `limit`, devolve no máximo `limit` linhas. `next_offset` aponta para o byte logo depois da última linha devolvida, e `done` só fica `True` quando não sobrou linha completa depois dela no `.gz`. Sem `limit`, o comportamento atual não muda.
  - `reads.session_header(conn, key: str) -> dict | None`. Procura em `session_logs` (com `LEFT JOIN sessions` para tokens/custo) e, se não achar, em `test_runs`. Campos: `key`, `issue_id`, `stage`, `activity`, `kind` (`session_kind` ou `"run_tests"`), `round`, `provider`, `model`, `status`, `started_at`, `finished_at`, `tokens`, `cost_usd`, `command`, `exit_code`, `failing_count`, `failure_summary`, `skills` e `outputs` (listas decodificadas), `error`, `log_path`. O `raw_path` não é lido.
  - `ui.http_api.STALE_AFTER = timedelta(minutes=10)`. Com `status == "running"` e o `mtime` do `log_path` (ou do `.gz`) mais velho que isso pelo `clock`, a resposta mostra `"stale"`; arquivo ausente com `running` também conta como `stale`.
  - `ui.http_api.LOG_PAGE_LINES = 2000`.
  - Rota `GET /api/sessions/{key}` → o cabeçalho, mais `issue: {"identifier", "title"}` e `duration_s`, sem `log_path`; 404 quando não acha.
  - Rota `GET /api/sessions/{key}/log?cursor=0` (`cursor: int = Query(0, ge=0)`) → `{"lines", "next_cursor", "done"}`. `ValueError` do `read_log` (fora do `log_dir`) → 404; sem `log_path` → `{"lines": [], "next_cursor": 0, "done": true}`.
  - Rota `GET /api/sessions/{key}/log/download` → `StreamingResponse` `application/x-ndjson` com o JSONL legível, descomprimido se for `.gz` (lê o `.jsonl` se existir, senão o `.gz`; nos dois casos checa que o caminho está dentro do `log_dir`, como o `read_log`). Header `Content-Disposition: attachment; filename="<identifier>-<activity>-<key[:8]>.jsonl"`. 404 quando não acha ou o arquivo não existe.

- [ ] **Step 1: Escrever os testes que falham.**
  - `test_log_reader`:
    - `test_limit_corta_e_continua`: 5 linhas, `limit=2` → 2 linhas; chamando de novo com `next_offset`, as próximas 2; a última chamada traz 1.
    - `test_limit_no_gz_done_so_no_fim`: no `.gz` com 3 linhas e `limit=2`, `done is False`; na seguinte, `done is True`.
  - `test_ui_reads`:
    - `test_session_header_ia_e_teste`.
    - `test_session_header_nao_le_raw`: a chave `raw_path` não está no dict.
  - `test_ui_api.SessionTest`:
    - `test_cabecalho`.
    - `test_stale`: `running` com mtime de 11 min atrás pelo `clock` → `status == "stale"`, e o banco continua `running`.
    - `test_log_cursor`: duas chamadas encadeadas pelo `next_cursor`.
    - `test_log_fora_do_dir_404`: `log_path` gravado como `../fora.jsonl`.
    - `test_log_apagado`: `lines == []` e `done is True`.
    - `test_download_gz`: o corpo é igual às linhas originais, com o `Content-Disposition` esperado.
    - `test_404`.
  - `test_ui_api.ReadOnlyTest.test_get_nao_altera_banco`: com o banco de fixture completo, faz `GET` em todas as rotas deste plano e compara o hash de `token_usage.db` (e a ausência de arquivos novos no tmp dir, `-wal`/`-shm` à parte) antes e depois.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src python3 -m unittest tests.test_log_reader tests.test_ui_reads tests.test_ui_api`.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: sessão, log por cursor e download na API da UI (PER-29)`.

---

### Task 8: docs e fechamento

**Files:**
- Modify: `docs/architecture.md`, `README.md`

- [ ] **Step 1: `docs/architecture.md`.**
  - Na árvore de `src/`, adicione `http_auth.py` e o pacote `ui/` (`reads`, `temporal_reads`, `collect`, `assemble`, `http_api`, uma linha cada).
  - Depois da seção do estado das issues (PER-27), crie a seção "API de leitura da UI (PER-29, parte 1)" com:
    - as rotas;
    - a abordagem B e as duas consultas ao visibility;
    - as regras: última atualização, janelas da Overview, tentativa = run, sessão `stale`, Temporal fora no meio da requisição vs. na subida, `run_tests` fora do custo;
    - que o log bruto não sai e o download usa Bearer (`fetch` + blob até a PER-30);
    - "sem deploy coordenado".
  - Na linha do `api.py`, mencione o router `/api` da UI.

- [ ] **Step 2: `README.md`.** `TEMPORAL_UI_URL` (default `http://localhost:8233`) e a frase de que a API da UI (`/api/...`) usa o mesmo `FACTORY_API_TOKEN` da API de provedores e fica desligada sem ele.

- [ ] **Step 3: Suíte completa.** `PYTHONPATH=src python3 -m tests.parallel`. Esperado: todos OK.

- [ ] **Step 4: Conferir** que `git status` não mostra `token_usage.db` nem `session-logs/` novos no cwd.

- [ ] **Step 5: Commit** — `docs: API de leitura da UI, parte 1 (PER-29)`.
