# PER-29 parte 2: API de leitura da UI (Projects e Project detail) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `GET /api/projects` (cards) e `GET /api/projects/{project_id}` (detalhe, com o "Up next" lido do Linear na hora e cache curto), só leitura.

**Architecture:** Quatro módulos novos em `software_factory/ui/`: `projects_reads.py` (SQL só leitura que a parte 1 não tem), `up_next.py` (query do Linear, parse puro e cache `UpNext`), `projects.py` (montagem pura dos cards e do detalhe) e `projects_api.py` (router `/api` próprio). As duas rotas reaproveitam `ui.collect.collect` para o estado de cada issue, e `assemble.select`/`row_json`/`parse_period` e `reads.tokens_json` da parte 1. `api.py` ganha só um import e uma linha de `include_router`.

**Tech Stack:** Python 3.12, FastAPI, `httpx` (via `LinearClient`), `temporalio` (client), `sqlite3`, `unittest` + `fastapi.testclient` + `httpx.MockTransport`.

**Spec:** `docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-parte-2-design.md` (leia antes de cada task). As convenções gerais (Bearer, `connect_readonly`, formato de tokens, Temporal fora) estão no design da parte 1, `docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-design.md`. Este plano não repete as regras de negócio.

## Global Constraints

- Outra sessão implementa a parte 3 (Usage) em paralelo. **Não modifique** `ui/reads.py`, `ui/assemble.py`, `ui/collect.py`, `ui/temporal_reads.py`, `ui/http_api.py` nem `tests/ui_fixtures.py`; só importe deles. Em `api.py`, só um import e uma linha. Helpers de teste novos ficam no próprio módulo de teste.
- Nenhuma dependência nova. Linear só por `linear.client.LinearClient` (`httpx` puro), só `query`.
- Toda leitura de SQLite usa `ui.reads.readonly` (`connect_readonly`). Nunca instancie um store de escrita para ler. Banco, tabela ou coluna ausente = sem dados, nunca 500.
- Tokens no JSON sempre por `reads.tokens_json(tokens, cost_usd)`; custo `null` quando nenhuma sessão tem custo, soma só dos conhecidos.
- Horas ISO 8601 UTC (`assemble.iso`); durações em segundos (`float`); chaves snake_case.
- Temporal com erro: 200, `temporal_available: false`, campos que dependem do estado `null`. Linear com erro: 200, `up_next.available: false`.
- Up next: sucesso em cache por **60 s**, falha por **15 s**, prazo de **5 s** por chamada, **5** itens, primeira página de **50** issues do Linear.
- Nenhum workflow ou activity muda: sem deploy coordenado.
- Testes: `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.<modulo>`; a suíte completa (`PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m tests.parallel`) só na Task 5.
- Commits: `<tipo>: <descrição> (PER-29)`, em português, terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Não faça push.

## Review Focus

1. **Linear lento ou fora com várias abas abertas:** o Linear recebe no máximo uma chamada por projeto a cada 15 s, e duas requisições simultâneas esperam a mesma chamada. Testes na Task 2 (`test_falha_cacheada`, `test_requisicoes_simultaneas_uma_chamada`, `test_timeout`).
2. **Projeto recém-criado, sem issue da fábrica:** detalhe com `empty: true`, só o cabeçalho, e o Linear não é chamado. Teste na Task 5 (`test_detalhe_projeto_vazio_nao_chama_linear`).
3. **Workspace novo (banco ausente):** `/api/projects` → `items: []`; detalhe → 404. Teste na Task 5.
4. **Sessões Codex sem custo misturadas com Claude:** soma só dos custos conhecidos; dia só com Codex na sparkline = `null`, não `0.0`. Testes nas Tasks 1 e 3.
5. **Issue mergeada sem `issue_merges` (anterior à PER-28) ou sem `started_at`:** merge cai em `issues.finished_at`; ciclo usa o primeiro run; sem nenhum dos dois, fica fora da mediana sem erro. Testes nas Tasks 1 e 4.

---

### Task 1: leituras só leitura de projetos

**Files:**
- Create: `src/software_factory/ui/projects_reads.py`
- Test: `tests/test_ui_projects_reads.py`

**Interfaces:**
- Consumes: `ui.reads.readonly`, `ui.reads.tables`, `ui.reads.columns`, `ui.reads.parse_iso`; `TokenCounts`.
- Produces:
  - `ProjectRow` (frozen dataclass): `project_id: str`, `name: str`, `prefix: str | None = None`, `description: str | None = None`, `url: str | None = None`, `repo: str | None = None`, `default_branch: str | None = None`, `test_command: str | None = None`, `trigger_labels: tuple[str, ...] = ()`.
  - `load_projects(conn) -> dict[str, ProjectRow]`: `trigger_labels` decodificado do JSON (inválido → `()`); coluna ausente → `None`.
  - `SessionCost` (frozen dataclass): `issue_id: str`, `stage: str`, `recorded_at: datetime`, `tokens: TokenCounts`, `cost_usd: float | None`.
  - `session_costs(conn, since: datetime) -> list[SessionCost]`: sessões com `recorded_at >= since` (data inválida ou nula fica fora).
  - `merge_times(conn) -> dict[str, datetime]`: `issue_merges.recorded_at`; sem linha lá, `issues.finished_at` das issues com `pr_state = 'merged'` (mesma regra do `reads.merges_between`, mas por issue).
  - `first_test_status(conn) -> dict[str, str]`: o `status` do `test_runs` de menor `started_at` de cada issue.
  - `answer_times(conn) -> dict[str, list[datetime]]`: `created_at` dos `events` com `kind = 'answer'`, por issue.

- [ ] **Step 1: Escrever os testes que falham** (banco montado com `tests.ui_fixtures.seed`):
  - `test_banco_ausente`: com `readonly(<inexistente>)`, as cinco funções devolvem `{}`/`[]` e o arquivo não é criado.
  - `test_load_projects`: `issue_snapshot(..., repo="o/r")` + `upsert_project` com `trigger_labels=("feature","bug")` (chame `MetadataStore(db).upsert_project(ProjectSnapshot("p1","Proj","PER","desc","https://linear.app/x/project/p1"), RepoTarget("o/r","make test",default_branch="main"), ("feature","bug"), now)`) → `ProjectRow("p1","Proj","PER","desc","https://linear.app/x/project/p1","o/r","main","make test",("bug","feature"))`.
  - `test_session_costs_desde`: sessões em `2026-12-01T10:00` e `2026-12-05T10:00` (uma com `cost_usd=None`, provedor `codex`) e `since=2026-12-03` → só a de 05/12, com `TokenCounts(10,20,30,40)` e o custo.
  - `test_merge_times`: issue A com `record_merge` em `2026-12-04T10:00`; issue B com `PullRecord` mergeado e `finished_at` (sem `issue_merges`) → as duas datas; issue com PR aberta fora.
  - `test_first_test_status`: dois `test_run` da mesma issue, o primeiro `PASSED` às 10:00 e o segundo `FAILED` às 11:00 (gravados nessa ordem inversa) → `"passed"`.
  - `test_answer_times`: `question_event("q1")` e `question_event("a1", kind="answer", question_key="q1", created_at="2026-12-05T11:00:00+00:00")` → `{"abc": [datetime(2026,12,5,11,tzinfo=UTC)]}`.
  - `test_banco_antigo`: banco criado à mão com `projects(project_id, name)` e `sessions` sem `provider` → `load_projects` e `session_costs` funcionam.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_projects_reads`. Esperado: `ModuleNotFoundError: software_factory.ui.projects_reads`.

- [ ] **Step 3: Implementar** as interfaces acima em `ui/projects_reads.py`, no estilo de `ui/reads.py` (checar `tables`/`columns` antes de cada SQL; `conn` pode ser `None`).

- [ ] **Step 4: Rodar e ver passar** (mesmo comando). Esperado: `OK`.

- [ ] **Step 5: Commit.**
  ```bash
  git add src/software_factory/ui/projects_reads.py tests/test_ui_projects_reads.py
  git commit -m "feat: leituras de projetos para a API da UI (PER-29)"
  ```

---

### Task 2: Up next (Linear ao vivo, com cache curto)

**Files:**
- Create: `src/software_factory/ui/up_next.py`
- Modify: `src/software_factory/config.py` (`Settings.linear_api_key`)
- Test: `tests/test_ui_up_next.py`, `tests/test_config.py`

**Interfaces:**
- Consumes: `LinearClient(api_key, transport=None).execute(query, variables)`; `dependencies.unfinished_blockers`, `RELATIONS_PAGE_SIZE`; `models.Blocker`, `models.STATE_TODO`; `Settings.trigger_labels`.
- Produces:
  - `Settings.linear_api_key: str | None = None`, lido de `LINEAR_API_KEY` (vazio → `None`), com `repr=False`.
  - `UP_NEXT_QUERY: str`: `issues(first: 50, filter: { project: { id: { eq: $projectId } }, state: { name: { eqIgnoreCase: "<STATE_TODO>" } } })` com `id identifier title url priority priorityLabel createdAt`, `labels(first: 50) { nodes { name } }`, `history(first: 50) { nodes { createdAt toState { name } } }` e `inverseRelations(first: RELATIONS_PAGE_SIZE) { nodes { type issue { identifier title url completedAt state { name type } } } }`. Variável `$projectId: ID!`.
  - `UpNextItem` (frozen dataclass): `identifier: str`, `title: str`, `url: str | None`, `type: str`, `priority: int`, `priority_label: str | None`, `todo_since: datetime`, `blocked_by: tuple[Blocker, ...]`.
  - `parse_up_next(nodes: list[dict], trigger_labels: Iterable[str], limit: int = 5) -> list[UpNextItem]`: só nós com label de gatilho (o `type` é a primeira, com a grafia do Linear); ordem prioridade 1→4 com 0 por último, depois `todo_since` crescente.
  - `UpNextResult` (frozen dataclass): `available: bool`, `reason: str | None` (`"not_configured"` | `"unavailable"` | `None`), `items: tuple[UpNextItem, ...]`, `fetched_at: datetime | None`.
  - `NOT_CONFIGURED: UpNextResult = UpNextResult(False, "not_configured", (), None)`.
  - `class UpNext`: `__init__(self, linear: LinearClient, trigger_labels: Iterable[str], clock: Callable[[], datetime] = <UTC now>, ttl: timedelta = timedelta(seconds=60), error_ttl: timedelta = timedelta(seconds=15), timeout_s: float = 5.0)`; `async get(self, project_id: str) -> UpNextResult`; `@classmethod from_settings(cls, settings: Settings) -> "UpNext | None"` (`None` sem `linear_api_key`).
  - `up_next_json(result: UpNextResult, now: datetime) -> dict`: `{"available", "reason", "fetched_at", "items": [{"identifier", "title", "url", "type", "priority": {"value", "label"}, "todo_since", "in_todo_s", "blocked_by": [{"identifier", "title", "state", "url"}]}]}`, com `in_todo_s = now - todo_since` calculado aqui.

- [ ] **Step 1: Escrever os testes que falham.** Linear falso: `httpx.MockTransport(handler)` que conta as chamadas e responde `{"data": {"issues": {"nodes": [...]}}}`; relógio mutável (`self.now`).
  - `test_config`: `LINEAR_API_KEY` ausente ou vazia → `linear_api_key is None`; definida → o valor, e não aparece no `repr(settings)`.
  - `test_parse_ordem`: nós com prioridade 0, 3, 1, 1 (o segundo de prioridade 1 entrou no To Do antes) → ordem `[1 antigo, 1 novo, 3, 0]`.
  - `test_parse_so_com_label_de_gatilho`: nó com labels `["Docs"]` e outro com `["Feature"]`, gatilhos `{"feature"}` → só o segundo, `type == "Feature"`.
  - `test_parse_todo_since`: `history` com entradas em `To Do` às 09:00 e 11:00 (fora de ordem) e em `In Progress` às 10:00 → `todo_since` 11:00; sem entrada em To Do → `createdAt`.
  - `test_parse_bloqueio`: `inverseRelations` com um `blocks` de issue `started` e um de issue `completed` → `blocked_by` só com a primeira.
  - `test_parse_limite`: 7 nós válidos → 5.
  - `test_get_variaveis`: o corpo enviado tem `variables == {"projectId": "p1"}`.
  - `test_cache_60s`: duas `get("p1")` → 1 chamada; avança 61 s → 2 chamadas. `get("p2")` faz a sua própria.
  - `test_falha_cacheada`: handler responde 500 → `available False`, `reason "unavailable"`; nova `get` em +10 s → ainda 1 chamada; em +16 s → 2 chamadas.
  - `test_429_e_erro_graphql`: 429 e `{"errors": [{"message": "x"}]}` → `unavailable`, sem exceção.
  - `test_timeout`: handler assíncrono que dorme mais que `timeout_s=0.05` → `unavailable`.
  - `test_requisicoes_simultaneas_uma_chamada`: `asyncio.gather(get("p1"), get("p1"))` com o handler lento (0.05 s) → 1 chamada, mesmo resultado.
  - `test_up_next_json`: `in_todo_s` sai de `now` (não de `fetched_at`): o mesmo resultado com `now` +30 s dá `in_todo_s` 30 s maior.
  - `test_from_settings`: sem chave → `None`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_up_next tests.test_config`. Esperado: `ModuleNotFoundError` e falha em `linear_api_key`.

- [ ] **Step 3: Implementar.** Em `get`: um `asyncio.Lock` por `project_id` (criado sob demanda); dentro dele, devolve o cache se `clock() < expires_at`; senão chama `linear.execute` sob `asyncio.timeout(timeout_s)`, captura **qualquer** `Exception` (o `LinearClient` levanta `ApplicationError`, `httpx.HTTPError` e `KeyError` para corpo sem `data`) e guarda o resultado com `expires_at = clock() + (ttl se sucesso, senão error_ttl)`. Em falha, registre `logger.warning` sem a chave. `fetched_at` = `clock()` da chamada.

- [ ] **Step 4: Rodar e ver passar** (mesmo comando). Esperado: `OK`.

- [ ] **Step 5: Commit.**
  ```bash
  git add src/software_factory/ui/up_next.py src/software_factory/config.py tests/test_ui_up_next.py tests/test_config.py
  git commit -m "feat: Up next do Linear com cache curto para a API da UI (PER-29)"
  ```

---

### Task 3: montagem dos cards de Projects

**Files:**
- Create: `src/software_factory/ui/projects.py`
- Test: `tests/test_ui_projects.py`

**Interfaces:**
- Consumes: Task 1 (`ProjectRow`, `SessionCost`); `assemble.IssueItem`, `assemble.select`, `assemble.iso`; `reads.tokens_json`; `issue_view.STATE_*`.
- Produces:
  - `cost_series(costs: list[SessionCost], project_of: dict[str, str], now: datetime) -> dict[str, list[dict]]`: por `project_id`, 7 `{"date": "YYYY-MM-DD", "cost_usd": float | None}` de `hoje-6` a hoje (UTC); dia sem sessão `0.0`, dia só com sessões sem custo `None`. `project_of` = `issue_id → project_id`.
  - `project_cards(projects: dict[str, ProjectRow], items: list[IssueItem], costs: list[SessionCost], merges: dict[str, datetime], *, start: datetime, end: datetime, now: datetime, states: frozenset[str] | None, type_: str | None, q: str | None, temporal_available: bool) -> list[dict]`: um card por projeto, com as chaves `id`, `name`, `prefix`, `url`, `repo`, `tokens`, `cost_series`, `executions` (`total`, `completed`), `failures` (`count`, `rate`, `previous_rate`, `trend`), `running`, `queued`, `needs_you`, `last_activity` (`identifier`, `title`, `state`, `at`), nas regras e na ordem do design (seção "Projects (cards)"). O período anterior é `[start - (end - start), start)`.

- [ ] **Step 1: Escrever os testes que falham.** Itens montados com os helpers `issue_run`, `item` e `usage_row` importados de `tests.test_ui_assemble` (só funções; `item(..., project_id="p1")` passa o campo para o `IssueRow`), com `NOW = 2026-12-05T12:00Z`, `start = NOW - 7d`, `end = NOW`.
  - `test_tokens_do_periodo_e_ordem`: p1 com sessões de 100 tokens no período e p2 com 500 → ordem `[p2, p1]`; sessão de p2 anterior ao período não soma.
  - `test_cost_series`: sessões de p1 em 05/12 (0.5 e `None`), 03/12 (só `None`) e 20/11 → 7 pontos de `2026-11-29` a `2026-12-05`; 05/12 = `0.5`, 03/12 = `None`, demais `0.0`.
  - `test_execucoes_e_falhas`: p1 com 4 issues no período (1 mergeada por `merges`, 1 `failed`) e 2 no anterior (2 `failed`) → `executions == {"total": 4, "completed": 1}`, `failures == {"count": 1, "rate": 0.25, "previous_rate": 1.0, "trend": "down"}`.
  - `test_trend_sem_periodo_anterior`: nenhuma issue no anterior → `previous_rate None`, `trend None`.
  - `test_agora_ignora_periodo`: issue `running` com última atualização há 20 dias e uma `queued` → `running 1`, `queued 1`; pergunta aberta em issue antiga → `needs_you True`.
  - `test_last_activity`: a issue de maior `updated_at` (fora do período inclusive) com o estado.
  - `test_filtro_q_e_tipo`: `q="pro"` acha `"Projeto X"` e não `"Outro"`; `type_="bug"` zera as contas de um projeto só com `feature`, mas o card continua.
  - `test_filtro_estado`: `states={"waiting"}` deixa só o projeto com issue aguardando.
  - `test_temporal_fora`: `temporal_available=False` → `failures`, `running` e `queued` `None`; `executions.completed` continua vindo de `merges`.
  - `test_projeto_sem_issue`: card com zeros, `tokens.cost_usd None`, `last_activity None`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_projects`. Esperado: `ModuleNotFoundError: software_factory.ui.projects`.

- [ ] **Step 3: Implementar** `cost_series` e `project_cards` em `ui/projects.py` (puro, sem I/O). Itens sem `issue.project_id` ou com projeto fora de `projects` são ignorados.

- [ ] **Step 4: Rodar e ver passar** (mesmo comando). Esperado: `OK`.

- [ ] **Step 5: Commit.**
  ```bash
  git add src/software_factory/ui/projects.py tests/test_ui_projects.py
  git commit -m "feat: cards de Projects na API da UI (PER-29)"
  ```

---

### Task 4: montagem do Project detail

**Files:**
- Modify: `src/software_factory/ui/projects.py`
- Test: `tests/test_ui_projects.py`

**Interfaces:**
- Consumes: Task 1 (`ProjectRow`); `assemble.row_json`, `assemble.iso`; `token_usage.STAGE_LABELS`; `statistics.median`.
- Produces:
  - `project_detail(project: ProjectRow, items: list[IssueItem], merges: dict[str, datetime], first_tests: dict[str, str], answers: dict[str, list[datetime]], *, start: datetime, end: datetime, now: datetime) -> dict`: `items` já são só os do projeto. Chaves: `header` (`id`, `name`, `prefix`, `url`, `repo`, `default_branch`, `done`: `{"merged", "since"}`), `empty`, `performance` (`merged`, `cycle_time_median_s`, `first_pass_green`, `human_interventions`, `cost_per_merged_usd`, cada um `{"current", "previous"}`), `where_time_and_money_go` (lista de `{"stage", "time_median_s", "cost_median_usd", "cost_share"}` na ordem de `STAGE_LABELS`), `about` (`description`, `links`: `{"linear", "repo"}`, `test_command`, `labels`) e `recent` (até 10 `row_json`). Com `empty`, tudo menos `header` e `empty` é `None`. **Não** inclui `up_next` (a rota acrescenta).

- [ ] **Step 1: Escrever os testes que falham** (mesmos helpers da Task 3):
  - `test_vazio`: sem itens → `empty True`, `header` preenchido (`done == {"merged": 0, "since": None}`), `performance`, `about`, `recent` e `where_time_and_money_go` `None`.
  - `test_cabecalho`: duas issues com `started_at` `2026-10-01` e `2026-11-01`, uma mergeada há um ano → `done == {"merged": 1, "since": "2026-10-01T00:00:00+00:00"}`.
  - `test_desempenho`: no período, A mergeada (início −3 d, merge −1 d, primeiro teste `passed`, custo 2.0) e B mergeada (início −6 d, merge −2 d, primeiro teste `failed`, custo `None`); no anterior, C mergeada → `merged {"current": 2, "previous": 1}`, `cycle_time_median_s.current == 3 dias em segundos` (mediana de 2 d e 4 d), `first_pass_green.current == 0.5`, `cost_per_merged_usd.current == 2.0`.
  - `test_ciclo_sem_started_at_usa_primeiro_run`: issue mergeada sem `started_at`, com run de plano 5 d antes do merge → 5 d; sem run e sem `started_at` → fica fora (`None` se for a única).
  - `test_first_pass_sem_teste`: mergeadas sem nenhum teste → `first_pass_green.current None`.
  - `test_intervencoes`: respostas em −1 d (issue não mergeada) e −9 d → `{"current": 1, "previous": 1}`.
  - `test_onde_vai_o_tempo`: duas mergeadas com runs de `implement` de 1 h e 3 h e custos de etapa `implement` 1.0 e 3.0, `plan` 1.0 e 1.0 → `implement`: `time_median_s 7200`, `cost_median_usd 2.0`, `cost_share 4/6`; `review` com `cost_share 0.0` e medianas `None`.
  - `test_about`: `links.repo == "https://github.com/o/r"`; sem repo → `None`; `labels` = `trigger_labels`.
  - `test_recentes`: 12 issues → 10, a mais recente primeiro, no formato de `row_json`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_projects`. Esperado: `ImportError: project_detail`.

- [ ] **Step 3: Implementar** `project_detail`. O custo por etapa sai de `item.usage.usage.stages[stage].cost_usd`; o tempo da etapa, da soma de `closed_at - started_at` dos runs da etapa (`closed_at` nulo = até `now`). Mediana só sobre os valores não nulos.

- [ ] **Step 4: Rodar e ver passar** (mesmo comando). Esperado: `OK`.

- [ ] **Step 5: Commit.**
  ```bash
  git add src/software_factory/ui/projects.py tests/test_ui_projects.py
  git commit -m "feat: detalhe do projeto na API da UI (PER-29)"
  ```

---

### Task 5: rotas, montagem no app e docs

**Files:**
- Create: `src/software_factory/ui/projects_api.py`
- Modify: `src/software_factory/api.py` (um import e uma linha, logo depois de `app.include_router(build_ui_router(...))`), `README.md`, `docs/architecture.md`
- Test: `tests/test_ui_projects_api.py`

**Interfaces:**
- Consumes: Tasks 1–4; `ui.http_api.UiBackend`, `ui.http_api.STATES`; `http_auth.bearer_dependency`; `ui.collect.collect`; `assemble.parse_period`; `up_next.UpNext`, `NOT_CONFIGURED`, `up_next_json`.
- Produces:
  - `build_projects_router(token: str, backend: UiBackend, up_next: UpNext | None) -> APIRouter`, `prefix="/api"`, com `Depends(bearer_dependency(token))`.
  - `GET /api/projects?q=&state=&type=&period=&from=&to=` → `{"items": project_cards(...), "temporal_available", "truncated"}`. `collect` com `since` = início do período anterior; `session_costs` com `since` = o menor entre o início do período e 00:00 UTC de hoje−6.
  - `GET /api/projects/{project_id}?period=&from=&to=` → `project_detail(...)` + `"up_next"` (`up_next_json(await up_next.get(id) if up_next else NOT_CONFIGURED, now)`; `None` com `empty`) + `"temporal_available"` + `"truncated"`. 404 se o projeto não está em `projects`.
  - Em `api.py`: `app.include_router(build_projects_router(settings.api_token, ui_backend, UpNext.from_settings(settings)))`.
  - Parâmetros inválidos (`state` desconhecido, `period` inválido, `range` sem `from`) → 422, como em `/api/executions`.

- [ ] **Step 1: Escrever os testes que falham.** App de teste: `FastAPI()` com `app.state.temporal = FakeVisibilityClient(...)` e `include_router(build_projects_router(TOKEN, UiBackend(..., clock=lambda: NOW), up_next))`, onde `up_next = UpNext(LinearClient("k", transport=MockTransport(...)), {"feature"}, clock=lambda: NOW)` ou `None`. Banco com `tests.ui_fixtures.seed`.
  - `test_sem_token_401`: `GET /api/projects` sem `Authorization` → 401.
  - `test_montado_no_app`: `create_app(Settings(linear_webhook_secret="s", api_token=TOKEN, token_usage_db=<outro db>), temporal_client=FakeVisibilityClient())` → `GET /api/projects` 200; com `api_token=None` → 404.
  - `test_lista`: dois projetos com sessões e execuções → `items` na ordem de tokens, com `running` vindo do `FakeVisibilityClient`, `temporal_available True`.
  - `test_lista_temporal_fora`: `FakeVisibilityClient(error=rpc_error())` → 200, `temporal_available False`, `running None`.
  - `test_lista_sem_banco` → `{"items": [], ...}`; `test_parametros_invalidos`: `state=xyz` e `period=range` sem `from` → 422.
  - `test_detalhe`: projeto com issue mergeada e Linear respondendo dois nós → `header.name`, `performance.merged.current == 1`, `up_next.available True` e 2 itens; uma segunda requisição não chama o Linear de novo.
  - `test_detalhe_linear_fora`: transport que responde 500 → 200, `up_next == {"available": False, "reason": "unavailable", ...}`.
  - `test_detalhe_sem_chave`: `up_next=None` → `up_next.reason == "not_configured"`.
  - `test_detalhe_projeto_vazio_nao_chama_linear`: projeto sem issue → `empty True`, `up_next None`, 0 chamadas ao transport.
  - `test_detalhe_404`: id desconhecido e banco ausente → 404.
  - `test_get_nao_escreve`: hash e mtime do arquivo do banco iguais antes e depois de `GET /api/projects` e do detalhe.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_projects_api`. Esperado: `ModuleNotFoundError: software_factory.ui.projects_api`.

- [ ] **Step 3: Implementar** o router e a linha em `api.py`. Rotas `async`; SQLite via `asyncio.to_thread` numa função que abre um único `readonly` e chama as leituras das Tasks 1 e `load_projects`; o client do Temporal vem de `request.app.state.temporal`.

- [ ] **Step 4: Rodar e ver passar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_projects_api tests.test_ui_api tests.test_api_startup`. Esperado: `OK`.

- [ ] **Step 5: Docs.**
  - `docs/architecture.md`: na árvore de `src/`, os quatro módulos novos sob `ui/`; nova subseção "API de leitura da UI (PER-29, parte 2): Projects", logo depois do item da parte 1, com as rotas, o período anterior, as definições de desempenho (ciclo, first-pass green, intervenções, custo por mergeada), as contagens "de agora" e o Up next (só issues com label de gatilho, cache 60 s/15 s, prazo 5 s, cache por processo). Registrar: sem deploy coordenado.
  - `README.md`: na tabela de variáveis, `LINEAR_API_KEY` passa a `worker, webhook` com "na `api`, opcional: liga o Up next da API da UI (só leitura)".

- [ ] **Step 6: Suíte completa.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m tests.parallel`. Esperado: todos passam.

- [ ] **Step 7: Commit.**
  ```bash
  git add src/software_factory/ui/projects_api.py src/software_factory/api.py tests/test_ui_projects_api.py README.md docs/architecture.md
  git commit -m "feat: rotas de Projects e Project detail na API da UI (PER-29)"
  ```
