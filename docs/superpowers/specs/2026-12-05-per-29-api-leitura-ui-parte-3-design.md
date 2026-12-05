# PER-29 (parte 3): API de leitura da UI — tela Usage

Issue: https://linear.app/joao-vitor-zanardo/issue/PER-29 · épica PER-24 · mock no Figma (frame
"v4 · Factory web — Usage").

Base: o design da parte 1 (`docs/superpowers/specs/2026-12-05-per-29-api-leitura-ui-design.md`), já
mergeado (PR #42). Valem dele, sem repetir aqui: as convenções de resposta (tokens em quatro partes com o
custo, ISO 8601 UTC, snake_case), o Bearer de `FACTORY_API_TOKEN`, a leitura só por
`storage.connect_readonly` e o "banco ausente = sem dados". A parte 2 (Projects) está sendo feita em
paralelo, em outro PR.

## Intenção

A tela Usage responde "para onde vai o custo". A métrica principal é o **custo estimado (US$)**; tokens
aparecem como detalhe. Os cortes são por projeto, etapa e tipo de sessão. Não há série diária (decisão do
usuário na revisão do mock). A tabela de issues explica o custo de cada uma (rodadas, correções,
perguntas); o estado ao vivo fica em Executions.

## Metas

- `GET /api/usage`: cards, custo por projeto × etapa, custo por tipo de sessão agrupado por etapa, mix de
  tokens por etapa e as opções dos filtros.
- `GET /api/usage/issues`: a tabela "Issues por custo", paginada.
- Filtros comuns às duas rotas: projeto, tipo, épico e período.
- `run_tests` fora do custo (já é assim: `sessions` só guarda sessões de IA).
- Testes com `unittest` e SQLite de fixture. Nenhuma das rotas fala com o Temporal.

## Fora do escopo

- Projects e Project detail (parte 2).
- Comparação com o período anterior nos cards (a issue não pede para a Usage).
- Série diária de custo.
- Qualquer mudança em workflow, activity ou schema: sem deploy coordenado.

## Restrições para evitar conflito com a parte 2

As duas partes saem de `main` ao mesmo tempo. O código novo fica em módulos novos e os arquivos existentes
quase não mudam:

- `ui/usage_reads.py` (SQL só leitura), `ui/usage.py` (montagem pura), `ui/usage_http.py` (router próprio
  com prefixo `/api`).
- Testes em arquivos novos: `tests/test_ui_usage_reads.py`, `tests/test_ui_usage.py`,
  `tests/test_ui_usage_api.py`. Helpers de fixture que faltarem ficam nesses arquivos, sem mexer em
  `tests/ui_fixtures.py`.
- `api.py` ganha só o import e um `include_router`, ao lado do router da UI, reaproveitando o mesmo
  `UiBackend`.
- Reaproveita sem alterar: `reads.readonly`, `tables`, `columns`, `tokens_json`, `parse_iso`,
  `latest_window`, `FIX_ACTIVITIES`, `IssueRow`/`load_issues`; `assemble.parse_period`, `iso`;
  `http_api.UiBackend`, `WINDOW_ALERT`; `http_auth.bearer_dependency`.
- Docs: seções novas no fim do que já existe em `docs/architecture.md` e `README.md`, para o merge com a
  parte 2 ser só concatenação.

## Design

### Universo de dados

Uma **sessão de uso** é uma linha de `sessions` com `recorded_at` no período. Cada sessão herda da sua
issue (`issues`, por `issue_id`) o projeto, o tipo e o épico. Os filtros cortam as sessões pela issue:

- `project`: `issues.project_id` igual.
- `type`: `issues.type`, sem diferenciar maiúsculas.
- `epic`: `issues.epic_identifier`, sem diferenciar maiúsculas.

Issue sem linha em `issues` (sem backfill) entra quando nenhum desses três filtros está ativo e sai quando
algum está. No corte por projeto, ela aparece como projeto `null` ("Sem projeto").

O custo de uma issue **no período** é a soma das suas sessões no período. Assim a soma da tabela de issues
bate com o card de custo. Decisão do autor.

### Período

`period`: `today` | `week` | `14d` | `30d` | `range` (com `from`/`to`). Default `30d`, porque custo se lê
melhor no mês que na semana (decisão do autor). `today`, `week`, `14d` e `range` seguem o
`assemble.parse_period` da parte 1. O `30d` (= `now - 30d`) é tratado em `usage.py`, sem mexer em
`parse_period`. Valor inválido ou `range` incompleto → 422.

### Tipo de sessão

O tipo é `sessions.session_kind` (PER-45). Sessões de antes da PER-45 não têm tipo: caem na `activity`
(ex.: `implement_fix`) e, sem ela, em `unknown`. Assim a tela não junta tudo num balde só. Decisão do
autor.

### Rodadas, correções e perguntas

- **Rodadas:** linhas de `review_rounds` da issue com `recorded_at` no período. Banco sem a tabela: o
  maior `round` das sessões de review no período, ou 0.
- **Correções:** sessões no período com `activity` em `FIX_ACTIVITIES` (`implement_fix`,
  `implement_review_fix`), mesma regra do `fix_attempts` da parte 1.
- **Perguntas:** `events` com `kind = 'question'` e `created_at` no período, abertas ou fechadas.

### Rotas

`GET /api/usage?project=&type=&epic=&period=&from=&to=`

- `period`: `{"start", "end"}` efetivos (ISO).
- `cards`:
  - `cost`: `tokens_json` de todas as sessões filtradas (custo e tokens totais).
  - `cost_per_merged_issue`: `{"cost_usd", "merged"}`. Issues que passam nos filtros e foram mergeadas no
    período (`issue_merges.recorded_at`; sem linha lá, `issues.finished_at` com `pr_state = 'merged'`,
    mesma regra do `merges_between`). Aqui o custo é o **total da issue**, de todas as sessões, não só as
    do período: o merge fecha a issue inteira. Custo = soma dos custos conhecidos ÷ mergeadas. Nenhuma
    mergeada ou nenhuma com custo conhecido → `null`. Mesma regra do `kpis.summarize`.
  - `cost_per_issue`: `{"median_usd", "mean_usd", "issues"}` sobre as issues com custo conhecido no
    período. `issues` conta só essas. Sem nenhuma → medianas `null`, `issues: 0`.
  - `window`: a janela de 5h do Claude, igual ao `/api/header` (`utilization`, `resets_at`, `alert` com
    `>= 0.8`), ou `null`. Os filtros não se aplicam a ela.
- `by_project`: um item por projeto com sessão no período, custo maior primeiro:
  `{"project": {"id", "name"} | null, "cost": tokens_json, "share": custo ÷ custo total | null,
  "stages": {"plan": tokens_json, "implement": ..., "review": ...}}`. Etapa sem sessão sai do dict.
- `by_kind`: um item por etapa (ordem de `STAGE_LABELS`) com sessão:
  `{"stage", "cost": tokens_json, "sessions", "kinds": [{"kind", "sessions", "cost": tokens_json}]}`, tipos
  com custo maior primeiro (custo `null` conta como 0 na ordem; empate por nome).
- `token_mix`: um item por etapa com sessão: `{"stage", "tokens": tokens_json, "sessions",
  "cost_per_session_usd"}`. `cost_per_session_usd` = custo ÷ sessões; `null` sem custo conhecido.
- `options`: o que alimenta os filtros, calculado sobre as sessões do período **sem** os filtros de
  projeto/tipo/épico: `projects` (`[{"id", "name"}]`, por nome), `types` e `epics`
  (`[{"identifier", "title"}]`), sem `null`.

`GET /api/usage/issues?project=&type=&epic=&period=&from=&to=&page=&page_size=`

- Uma linha por issue com sessão no período, custo maior primeiro (custo `null` no fim; empate pelo
  `identifier`). `page` começa em 1; `page_size` default 25, máximo 100.
- Linha: `identifier`, `issue_id`, `title`, `url`, `project` (`{"id", "name"}` ou `null`), `type`,
  `cost` (`tokens_json` da issue no período), `stages` (por etapa, `tokens_json`), `sessions`, `rounds`,
  `fixes`, `questions` e `median_multiple` (custo da issue ÷ mediana do card `cost_per_issue`, com duas
  casas; `null` sem custo ou com mediana `null`/0).
- Resposta: `{"items", "total", "page", "page_size", "median_usd"}`.

Parâmetros inválidos (`page=0`, `page_size=101`, `period=xyz`, `range` sem `from`) → 422. Banco ausente →
200 com zeros, listas vazias e `null` nos custos.

As duas rotas são `def` (threadpool): só leem o SQLite. O universo de sessões é montado em memória e
filtrado em Python, como a abordagem B da parte 1. Com ~5 projetos são milhares de sessões por mês, o que
é trivial.

### Testes

- `test_ui_usage_reads`: leitura das sessões com a issue, merges, rodadas e perguntas; banco antigo (v3,
  sem `session_kind`/`round`, sem `review_rounds`/`issue_merges`/`events`) e banco ausente.
- `test_ui_usage`: montagem pura (filtros, issue sem metadado, cards, mediana, ordenação, tipo com
  fallback, `30d`).
- `test_ui_usage_api`: `TestClient` com 401 sem token, rotas ausentes sem token configurado, 422, banco
  ausente e "o `GET` não altera o banco" (hash antes e depois).

### Docs

- `docs/architecture.md`: seção "API de leitura da UI (PER-29, parte 3: Usage)" com as rotas e as regras
  acima (universo de sessões, custo no período × custo total no merge, tipo com fallback, `30d`). A árvore
  de `src/` ganha `usage_reads.py`, `usage.py` e `usage_http.py`.
- `README.md`: nada novo (sem variável nem comando).
- Sem deploy coordenado.

## O que fica com quem implementar

- O SQL de cada leitura, desde que seja só leitura e tolere banco antigo.
- Nomes internos e a divisão exata das funções entre `usage_reads` e `usage`, respeitando as interfaces do
  plano.
