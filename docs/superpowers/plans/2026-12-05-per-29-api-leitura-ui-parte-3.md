# PER-29 parte 3: API de leitura da UI (tela Usage) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rotas `GET /api/usage` e `GET /api/usage/issues`, só leitura, que mostram para onde vai o custo: cards, projeto × etapa, tipo de sessão por etapa, mix de tokens e issues por custo.

**Architecture:** Três módulos novos em `software_factory/ui/`. `usage_reads.py` lê as sessões do período e os contadores por SQL (`reads.readonly`). `usage.py` (puro) filtra e agrega. `usage_http.py` tem um router próprio com prefixo `/api`, montado no `api.py` com uma linha ao lado do router da UI. Não fala com o Temporal.

**Tech Stack:** Python 3.12, FastAPI, `sqlite3`, `unittest` + `fastapi.testclient`.

**Spec:** `docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-parte-3-design.md`. Leia antes de cada task: este plano não repete as regras de negócio que estão lá. As convenções comuns estão no design da parte 1 (`docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-design.md`).

## Global Constraints

- Nenhuma dependência nova. GitHub, Linear e Temporal não são chamados.
- Código novo só em `ui/usage_reads.py`, `ui/usage.py` e `ui/usage_http.py`. Testes só em `tests/test_ui_usage_reads.py`, `tests/test_ui_usage.py` e `tests/test_ui_usage_api.py`. **Não altere** `ui/reads.py`, `ui/assemble.py`, `ui/collect.py`, `ui/http_api.py`, `ui/temporal_reads.py` nem `tests/ui_fixtures.py`: a parte 2 (Projects) mexe neles em paralelo. Helpers de teste que faltarem ficam no próprio arquivo de teste.
- Em `src/software_factory/api.py`, só o import de `build_usage_router` e uma linha `app.include_router(...)` logo depois do `include_router` da UI.
- Reaproveite sem copiar: `reads.readonly`, `tables`, `columns`, `tokens_json`, `parse_iso`, `latest_window`, `load_issues`, `IssueRow`, `FIX_ACTIVITIES`; `assemble.parse_period`, `iso`; `http_api.UiBackend`, `WINDOW_ALERT`; `http_auth.bearer_dependency`.
- Toda leitura de SQLite usa `reads.readonly`. Nunca instancie um store de escrita para ler (os construtores criam tabelas).
- Banco ausente, tabela ausente ou coluna ausente (banco antigo) = sem dados, nunca 500.
- Tokens no JSON sempre por `reads.tokens_json` (`input`, `output`, `cache_write`, `cache_read`, `total`, `cost_usd`). Custo = soma dos custos conhecidos; nenhum conhecido → `null`, nunca `0`.
- Horas em ISO 8601 UTC; chaves em snake_case.
- Nenhum workflow, activity ou schema muda: sem deploy coordenado.
- Testes: `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_<modulo>` durante a task; a suíte completa (`PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m tests.parallel`) só na Task 4.
- Commits: `<tipo>: <descrição> (PER-29)`, em português, terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Sessões Codex sem custo misturadas com sessões com custo:** os cards, `by_project`, `by_kind` e a tabela somam só os custos conhecidos; issue só com sessões sem custo fica fora da mediana e da média e tem `median_multiple: null`. Testes nas Tasks 2 e 3.
2. **Issue sem linha em `issues` (sem backfill):** entra sem filtro (projeto `null`, `identifier = issue_id`) e sai com qualquer filtro de projeto, tipo ou épico. Teste na Task 2.
3. **Banco antigo (v3)**, sem `session_kind`/`round` e sem `review_rounds`/`issue_merges`/`events`: as rotas respondem 200. O tipo cai na `activity` e as rodadas no maior `round` (0 sem coluna). Testes nas Tasks 1 e 3.
4. **`recorded_at` na borda do período:** `[start, end)`. Uma sessão exatamente em `end` fica de fora, e uma com `recorded_at` vazio ou inválido é ignorada sem erro. Teste na Task 1.
5. **Workspace novo (banco ausente):** `/api/usage` devolve custos `null`, zeros e listas vazias; `/api/usage/issues` devolve `items: []`, `total: 0`. Nenhum arquivo é criado. Teste na Task 3.

---

### Task 1: leituras da Usage no SQLite

**Files:**
- Create: `src/software_factory/ui/usage_reads.py`
- Test: `tests/test_ui_usage_reads.py`

**Interfaces:**
- Consumes: `reads.tables`, `reads.columns`, `reads.parse_iso`; `TokenCounts`.
- Produces:
  - `@dataclass(frozen=True) UsageSession`: `key: str`, `issue_id: str`, `stage: str`, `activity: str | None`, `kind: str | None` (`session_kind`), `round: int | None`, `provider: str`, `recorded_at: datetime`, `tokens: TokenCounts`, `cost_usd: float | None`.
  - `load_sessions(conn, start: datetime, end: datetime) -> list[UsageSession]`: sessões com `recorded_at` em `[start, end)` (comparado como data, via `parse_iso`); `recorded_at` vazio ou inválido é ignorado. Sem `session_kind`/`round`/`provider`: `None`, `None`, `"claude"`.
  - `total_costs(conn, issue_ids: Iterable[str]) -> dict[str, float | None]`: custo de **todas** as sessões de cada issue, em qualquer data. Só as issues pedidas; issue sem custo conhecido → `None`.
  - `merged_between(conn, start: datetime, end: datetime) -> set[str]`: os `issue_id` mergeados em `[start, end)`. Mesma regra do `reads.merges_between` (`issue_merges.recorded_at` vale mais que `issues.finished_at` com `pr_state = 'merged'`), mas devolve os ids.
  - `review_rounds_between(conn, start: datetime, end: datetime) -> dict[str, int] | None`: linhas de `review_rounds` por issue com `recorded_at` no período; `None` quando a tabela não existe (quem chama usa o fallback).
  - `questions_between(conn, start: datetime, end: datetime) -> dict[str, int]`: `events` com `kind = 'question'` e `created_at` no período, por issue.
  - Com `conn is None`, todas devolvem vazio (`[]`, `{}`, `set()`); `review_rounds_between` devolve `None`.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_ui_usage_reads.py`. Monte o banco com `tests.ui_fixtures.seed`, `session_record`, `issue_snapshot` e `question_event`. Para as rodadas, use `TokenStore(path).record_review_round(ReviewRoundRecord(...))`. Período `START = 2026-12-01T00:00Z`, `END = 2026-12-05T12:00Z`.
  - `test_sessoes_no_periodo`: sessões em `2026-11-30T23:59Z` (fora), `2026-12-02T10:00Z` (dentro, `kind="implement"`, `round=2`, `provider="codex"`, `cost_usd=None`) e exatamente `END` (fora) → um item, com `kind == "implement"`, `round == 2`, `provider == "codex"`, `cost_usd is None` e `tokens == TokenCounts(10, 20, 30, 40)`.
  - `test_recorded_at_invalido_ignorado`: uma sessão com `recorded_at=""` não entra e não levanta.
  - `test_total_costs_todas_as_datas`: issue `a` com 1.0 em novembro e 0.5 em dezembro; `b` só com `None` → `{"a": 1.5, "b": None}`; `total_costs(conn, ["a"])` não traz `b`.
  - `test_merged_between`: `a` em `issue_merges` dentro; `b` só com `issues.finished_at` dentro e `pr_state='merged'` (via `PullRecord` no `issue_snapshot`); `c` em `issue_merges` fora, mas com `finished_at` dentro → `{"a", "b"}`.
  - `test_rodadas_e_perguntas`: 2 rodadas de `a` dentro e 1 fora → `{"a": 2}`; uma pergunta fechada e uma aberta de `a` dentro, uma fora → `{"a": 2}`.
  - `test_banco_antigo`: banco criado à mão só com `sessions` no DDL da v3 (sem `provider`, `session_kind`, `round`) → `load_sessions` devolve a sessão com `kind None`, `round None` e `provider "claude"`; `review_rounds_between` → `None`; `merged_between` → `set()`; `questions_between` → `{}`.
  - `test_banco_ausente`: `with reads.readonly(<inexistente>) as conn` → todas respondem vazio e o arquivo não é criado.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_usage_reads`. Esperado: `ModuleNotFoundError: software_factory.ui.usage_reads`.

- [ ] **Step 3: Implementar** as interfaces acima. Cada função checa `tables()`/`columns()` antes de consultar. O filtro de período é feito em Python com `parse_iso`, como o `reads.cost_between`.

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: leituras da tela Usage no SQLite (PER-29)`.

---

### Task 2: montagem pura da Usage

**Files:**
- Create: `src/software_factory/ui/usage.py`
- Test: `tests/test_ui_usage.py`

**Interfaces:**
- Consumes: `UsageSession` (Task 1); `reads.IssueRow`, `reads.tokens_json`, `reads.FIX_ACTIVITIES`; `assemble.parse_period`; `token_usage.STAGE_LABELS`, `STAGE_REVIEW`, `TokenCounts`.
- Produces:
  - `PERIODS = ("today", "week", "14d", "30d", "range")`, `DEFAULT_PERIOD = "30d"`, `UNKNOWN_KIND = "unknown"`.
  - `resolve_period(period: str, from_: str | None, to: str | None, now: datetime) -> tuple[datetime, datetime]`: `30d` → `(now - 30d, now)`; os demais delegam a `parse_period`. `ValueError` para o resto.
  - `@dataclass(frozen=True) UsageFilter(project: str | None = None, type: str | None = None, epic: str | None = None)`, com a propriedade `active: bool` (algum preenchido).
  - `issue_matches(issue: IssueRow | None, f: UsageFilter) -> bool`: sem filtro ativo, `True`. Com filtro ativo, `False` para `None` ou para uma issue sem linha em `issues` (`title is None`, como devolve o `load_issues`). `type` e `epic` comparam sem diferenciar maiúsculas.
  - `apply_filter(sessions: list[UsageSession], issues: dict[str, IssueRow], f: UsageFilter) -> list[UsageSession]`.
  - `session_kind(session: UsageSession) -> str`: `kind`, senão `activity`, senão `UNKNOWN_KIND`.
  - `sum_cost(sessions: Iterable[UsageSession]) -> tuple[TokenCounts, float | None]`.
  - `issue_costs(sessions) -> dict[str, float | None]`: custo no período por issue.
  - `cost_stats(sessions) -> dict`: `{"median_usd", "mean_usd", "issues"}` sobre as issues com custo conhecido (`statistics.median`/`mean`).
  - `cards(sessions, issues, f: UsageFilter, merged: set[str], totals: dict[str, float | None], window: dict | None) -> dict`: `{"cost": tokens_json, "cost_per_merged_issue": {"cost_usd", "merged"}, "cost_per_issue": cost_stats(...), "window": window}`. As mergeadas contam só se `issue_matches`; o custo delas vem de `totals`.
  - `by_project(sessions, issues) -> list[dict]`, `by_kind(sessions) -> list[dict]`, `token_mix(sessions) -> list[dict]` e `options(sessions, issues) -> dict`, no formato do design. Em `by_project`, ordem: custo desc (`None` = 0), depois o nome; projeto `null` por último no empate.
  - `issue_rows(sessions, issues, rounds: dict[str, int] | None, questions: dict[str, int]) -> list[dict]`: as linhas do design, ordenadas por custo desc (`None` no fim), depois o `identifier`. Com `rounds is None`, rodadas = maior `round` das sessões de `STAGE_REVIEW` da issue (0 sem nenhum). `median_multiple = round(custo ÷ mediana, 2)`.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_ui_usage.py`. Um helper local `us(key, issue, stage, cost, *, kind=None, activity="x", round=None, tokens=TokenCounts(1, 2, 3, 4))` monta `UsageSession`. Cenário base:
  - `issues`: `a` = `IssueRow("a", "PER-1", "A", project_id="p1", project_name="Proj", type="feature", epic_identifier="PER-100", epic_title="Épico")` e `b` = `IssueRow("b", "PER-2", "B", project_id="p2", project_name="Outro", type="bug")`. `c` não tem linha.
  - `sessions`: `a` plan 1.0 (`kind="plan"`); `a` implement 2.0 (`kind="implement"`); `a` implement 1.0 (`kind=None`, `activity="implement_fix"`); `b` review 0.5 (`kind="lens_security"`, `round=1`); `b` review `None` (`kind=None`, `activity=None`, `round=3`); `c` implement 0.5 (`kind="implement"`).

  Testes:
  - `test_resolve_period_30d`: `now - 30 dias`; `"week"` igual a `parse_period`; `"xyz"` → `ValueError`.
  - `test_filtro_sem_metadado`: sem filtro → 6 sessões; `UsageFilter(project="p1")` → só as 3 de `a`; `type="FEATURE"` → `a`; `epic="per-100"` → `a`; `type="bug"` → as 2 de `b` (nunca `c`).
  - `test_session_kind_fallback`: `"implement"`, `"implement_fix"` e `"unknown"`.
  - `test_cards`: `merged={"a", "b"}`, `totals={"a": 6.0, "b": None}` → `cost.cost_usd == 5.0`, `cost_per_merged_issue == {"cost_usd": 3.0, "merged": 2}`, `cost_per_issue == {"median_usd": 0.5, "mean_usd": 5/3, "issues": 3}` (`assertAlmostEqual` na média). Com `UsageFilter(type="bug")` e as sessões filtradas → `cost_per_merged_issue == {"cost_usd": None, "merged": 1}`.
  - `test_cards_vazio`: sem sessões → `cost.cost_usd is None`, `cost_per_merged_issue == {"cost_usd": None, "merged": 0}`, `cost_per_issue == {"median_usd": None, "mean_usd": None, "issues": 0}`.
  - `test_by_project`: ordem `p1` (4.0, `share` 0.8), `p2` (0.5, 0.1), `null` (0.5, 0.1). `p1.stages` tem `plan` e `implement`, sem `review`.
  - `test_by_kind`: `implement` com `cost_usd` 3.5, `sessions` 3 e `kinds` `[implement 2.5 (2), implement_fix 1.0 (1)]`. `review` com `kinds` `[lens_security 0.5 (1), unknown None (1)]`.
  - `test_token_mix`: `review.cost_per_session_usd == 0.25`; uma etapa só com sessões sem custo → `None`.
  - `test_options`: `projects == [{"id": "p2", "name": "Outro"}, {"id": "p1", "name": "Proj"}]` (por nome), `types == ["bug", "feature"]`, `epics == [{"identifier": "PER-100", "title": "Épico"}]`.
  - `test_issue_rows`: ordem `PER-1`, `PER-2`, `c`. `PER-1` com `median_multiple == 8.0` e `fixes == 1`. `PER-2` com `rounds == 3` (fallback, `rounds=None`) e `questions == 2` (`questions={"b": 2}`). `c` com `project is None` e `identifier == "c"`. Com `rounds={"b": 1}`, `PER-2.rounds == 1`.
  - `test_issue_rows_custo_none`: uma issue só com sessão sem custo vem por último, com `median_multiple is None`.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_usage`. Esperado: `ModuleNotFoundError`.

- [ ] **Step 3: Implementar** as interfaces. `share` = custo do projeto ÷ custo total, `None` quando um dos dois é `None` ou o total é 0.

- [ ] **Step 4: Rodar.** Mesmo comando. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: agregações da tela Usage (PER-29)`.

---

### Task 3: rotas `/api/usage` e `/api/usage/issues`

**Files:**
- Create: `src/software_factory/ui/usage_http.py`
- Modify: `src/software_factory/api.py` (import + uma linha depois de `app.include_router(build_ui_router(...))`)
- Test: `tests/test_ui_usage_api.py`

**Interfaces:**
- Consumes: Tasks 1 e 2; `http_api.UiBackend`, `http_api.WINDOW_ALERT`; `reads.readonly`, `load_issues`, `latest_window`; `assemble.iso`; `http_auth.bearer_dependency`.
- Produces:
  - `build_usage_router(token: str, backend: UiBackend) -> APIRouter` com `prefix="/api"` e `dependencies=[Depends(bearer_dependency(token))]`. Rotas `def` (threadpool).
  - Parâmetros comuns: `project`, `type` (alias de `type_`), `epic`, `period: str = DEFAULT_PERIOD`, `from` (alias de `from_`), `to`. Um `ValueError` de `resolve_period` vira 422.
  - `GET /api/usage` → `{"period": {"start", "end"}, "cards", "by_project", "by_kind", "token_mix", "options"}`. As `options` usam as sessões do período **antes** do filtro. `window` é o mesmo JSON do `/api/header` (`utilization`, `resets_at`, `alert`), montado aqui a partir de `latest_window(conn, "claude", now)`.
  - `GET /api/usage/issues` (mais `page: int = Query(1, ge=1)` e `page_size: int = Query(25, ge=1, le=100)`) → `{"items", "total", "page", "page_size", "median_usd"}`.
  - Em `api.py`: `app.include_router(build_usage_router(settings.api_token, ui_backend))`, dentro do mesmo `if settings.api_token:`.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_ui_usage_api.py`. Copie o `setUp`/`client()` de `tests/test_ui_api.py` (`UiApiTestCase`: `NOW = 2026-12-05T12:00Z`, `UiBackend` com `clock`, `providers.db` à parte); não importe nem altere aquele arquivo.
  - `test_sem_token_401` e `test_sem_token_configurado_rotas_nao_existem` (404 com `api_token=None`).
  - `test_usage`: duas issues em projetos diferentes, sessões nos últimos 30 dias e uma de 40 dias atrás (fora do default `30d`) → `cards.cost.cost_usd` sem a antiga, `by_project` com 2 itens, `options.projects` com 2. Com `?project=p1`, `cards.cost` só de `p1` e `options.projects` ainda com 2.
  - `test_usage_window`: janela do Claude em 0.85 → `cards.window == {"utilization": 0.85, "resets_at": <iso>, "alert": True}`.
  - `test_cost_per_merged_usa_custo_total`: issue mergeada há 2 dias, com uma sessão de 1.0 há 40 dias e uma de 0.5 há 3 dias → `cost_per_merged_issue == {"cost_usd": 1.5, "merged": 1}` e `cards.cost.cost_usd == 0.5`.
  - `test_issues_paginadas`: 3 issues de custos 3.0, 2.0 e 1.0, `page=2&page_size=2` → um item (o de 1.0), `total == 3`, `median_usd == 2.0`.
  - `test_parametros_invalidos`: `period=xyz`, `period=range` sem `from`, `page=0`, `page_size=101` → 422.
  - `test_sem_banco`: `/api/usage` → `cards.cost.cost_usd is None`, `by_project == []`, `options == {"projects": [], "types": [], "epics": []}`; `/api/usage/issues` → `items == []`, `total == 0`; o arquivo do banco não existe depois.
  - `test_banco_antigo`: banco v3 criado à mão (só `sessions`, sem `session_kind`/`round`) → as duas rotas respondem 200 e `by_kind[0].kinds[0].kind` é a `activity`.
  - `test_get_nao_altera_banco`: hash e `mtime` de `token_usage.db` iguais antes e depois de `GET` nas duas rotas (com e sem filtros), como o `ReadOnlyTest` da parte 1.

- [ ] **Step 2: Rodar e ver falhar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_usage_api`. Esperado: 404 nas rotas novas / `ImportError`.

- [ ] **Step 3: Implementar** o router e a linha no `api.py`. Uma única conexão `readonly` por requisição: `load_sessions`, `load_issues(conn, ids das sessões ∪ merged)`, `merged_between`, `total_costs(conn, merged)`, `review_rounds_between`, `questions_between` e `latest_window`.

- [ ] **Step 4: Rodar.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m unittest tests.test_ui_usage_api tests.test_ui_api tests.test_api_startup`. Esperado: OK.

- [ ] **Step 5: Commit** — `feat: rotas da tela Usage na API da UI (PER-29)`.

---

### Task 4: docs e fechamento

**Files:**
- Modify: `docs/architecture.md`

- [ ] **Step 1: `docs/architecture.md`.** Para o merge com a parte 2 ser só concatenação, acrescente sem reescrever o que já existe:
  - na árvore de `src/`, depois das linhas do pacote `ui/`, uma linha para cada um de `usage_reads.py`, `usage.py` e `usage_http.py`;
  - depois da seção "API de leitura da UI (PER-29, parte 1)", a seção "API de leitura da UI (PER-29, parte 3: Usage)" com:
    - as duas rotas e os filtros;
    - o universo de sessões (`recorded_at` no período, cortado pela issue; issue sem metadado sai com filtro);
    - o custo no período nos cards e na tabela, contra o custo total no `cost_per_merged_issue`;
    - o tipo com fallback (`session_kind` → `activity` → `unknown`) e as rodadas com fallback;
    - o default `30d`;
    - que não fala com o Temporal e não pede deploy coordenado.
  - `README.md` não muda (sem variável nem comando novo).

- [ ] **Step 2: Suíte completa.** `PYTHONPATH=src /home/joaov/projects/software-factory/.venv/bin/python -m tests.parallel`. Esperado: todos OK.

- [ ] **Step 3: Conferir** que `git status` não mostra `token_usage.db` nem `session-logs/` novos no cwd e que `git diff main --stat` só toca os arquivos listados neste plano.

- [ ] **Step 4: Commit** — `docs: API de leitura da UI, parte 3 (PER-29)`.
