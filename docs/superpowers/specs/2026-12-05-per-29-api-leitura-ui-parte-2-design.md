# PER-29 (parte 2): API de leitura da UI — Projects e Project detail

Issue: https://linear.app/joao-vitor-zanardo/issue/PER-29 · épica PER-24 · mock no Figma (página "Fluxos").
Design da parte 1 (base, convenções, abordagem B): `2026-12-05-per-29-api-leitura-ui-design.md`. Tudo o que
ele fixa vale aqui e não é repetido: Bearer `FACTORY_API_TOKEN`, `connect_readonly`, banco ausente = sem
dados, tokens em quatro partes com o custo (`reads.tokens_json`), ISO 8601 UTC, durações em segundos,
Temporal fora = 200 com `temporal_available: false`.

## Intenção

Segundo dos três planos da PER-29. Entrega as telas **Projects** (cards) e **Project detail**, incluindo o
"Up next", a única leitura da API que vai ao Linear na hora. Usage é a parte 3 e está fora daqui.

## Metas

- `GET /api/projects`: um card por projeto, com busca por nome, filtros por estado, tipo e período e
  ordenação por uso de tokens.
- `GET /api/projects/{project_id}`: cabeçalho, desempenho do período contra o anterior, "Up next", "About",
  "Where time and money go" e issues recentes. Projeto sem issue da fábrica: só o cabeçalho.
- "Up next" lido do Linear com cache curto em memória, sem estourar o rate limit e sem derrubar a rota
  quando o Linear falha.
- Testes com `unittest`, SQLite de fixture, `FakeVisibilityClient` e Linear mockado por
  `httpx.MockTransport` (o `LinearClient` já aceita `transport`).

## Fora do escopo

- Usage (parte 3), ações (PER-53), login com cookie (PER-30), SSE.
- Mudança em workflow ou activity: sem deploy coordenado.
- Gravar no banco qualquer coisa vinda do Linear (o "Up next" vive só no cache do processo).

## Restrições de convivência com a parte 3

A parte 3 é planejada e implementada em paralelo, noutro worktree. Para os dois PRs não brigarem:

- Código novo só em módulos novos: `ui/projects_reads.py`, `ui/projects.py`, `ui/up_next.py`,
  `ui/projects_api.py`.
- Nenhuma mudança em `ui/reads.py`, `ui/assemble.py`, `ui/collect.py`, `ui/temporal_reads.py` ou
  `ui/http_api.py`; só se importa o que eles já expõem.
- `api.py` ganha um import e uma linha de `include_router`, logo depois da do router da UI.
  `config.py` ganha um campo. `README.md` e `docs/architecture.md` ganham subseções próprias.
  Conflito que sobrar é de linhas vizinhas: resolve-se mantendo as duas.

## Decisões

### De onde vêm os projetos

A tabela `projects` (PER-26) é a lista. A issue entra no projeto por `issues.project_id`. Issue sem
projeto (sem backfill ou sem projeto no Linear) não aparece em Projects. Não há card para projeto que só
existe no Linear: a fábrica só conhece projetos de issues que ela tocou.

O identificador na URL é o `project_id` (id do Linear, como em `project_json` da parte 1). Projeto fora da
tabela → 404.

### Base comum: `collect` da parte 1

As duas rotas chamam `ui.collect.collect(db, temporal, since, now)`, com `since` = início do período
anterior. Assim o mesmo `IssueItem` (estado, runs, uso, pergunta aberta, última atualização) alimenta
Executions, Overview e Projects, sem segunda regra de estado. A seleção do visibility já traz as issues
rodando e na fila, qualquer que seja a idade do run.

### Período

`period`, `from` e `to` com as mesmas regras e o mesmo `parse_period` da lista de Executions (default
`week`). O período anterior tem o mesmo tamanho e termina onde o atual começa. "Issue no período" = a
última atualização cai nele (`assemble.select`, a mesma regra de Executions).

### Projects (cards)

Parâmetros: `q` (trecho do nome, sem diferenciar maiúsculas), `state` (um ou vários `STATE_*`, 422 para
desconhecido), `type`, `period`/`from`/`to`.

- `type` restringe todas as contas do card às issues desse tipo.
- `state` filtra **projetos**: fica o projeto que tem agora alguma issue (do tipo pedido) num dos estados.
- Ordenação: `tokens.total` do período, decrescente; empate pelo nome.

Por projeto:

- `tokens`: soma das sessões (`sessions.recorded_at` no período) das issues do projeto, em quatro partes,
  com o custo.
- `cost_series`: 7 pontos, um por dia UTC, de hoje − 6 até hoje, independente do período (é a
  sparkline). Cada ponto: `date` (`YYYY-MM-DD`) e `cost_usd` (`null` quando o dia não tem custo conhecido;
  dia sem sessão é `0.0`).
- `executions`: `total` = issues no período; `completed` = destas, as mergeadas (merge pelo SQLite:
  `issue_merges`, ou `issues.pr_state = 'merged'`), para não depender do Temporal.
- `failures`: `count` e `rate` = issues no período no estado `failed`; `previous_rate` = a mesma conta no
  período anterior; `trend` = `up`/`down`/`flat` comparando as duas taxas (`null` se algum dos dois
  períodos não tem issue). Sem Temporal, o bloco inteiro é `null`.
- `running` (estado `running` ou `waiting`) e `queued`: contagens de agora, sem o filtro de período.
  Sem Temporal, `null`.
- `needs_you`: alguma issue do projeto com pergunta aberta (`events`), sem o filtro de período.
- `last_activity`: a issue do projeto com a última atualização mais recente (identifier, título, estado,
  `at`), sem o filtro de período; `null` sem issue.

### Project detail

- **Cabeçalho:** id, nome, prefixo, url do Linear, repo, branch default e `done`: `merged` (total de
  issues mergeadas do projeto, desde sempre) e `since` (o `started_at` mais antigo das issues do projeto).
- **`empty`:** `true` quando o projeto não tem nenhuma issue (nem em `issues`, nem no visibility). Nesse
  caso só o cabeçalho vem preenchido; as outras seções são `null` e o Linear não é chamado.
- **Desempenho** (`current`/`previous` cada um), sobre as issues do projeto **mergeadas** no período (pela
  data do merge, não pela última atualização):
  - `merged`: quantas.
  - `cycle_time_median_s`: mediana de merge − início, com início = `issues.started_at` ou, sem ele, o
    primeiro run do visibility. `null` sem amostra.
  - `first_pass_green`: fração (0–1) das mergeadas cujo **primeiro** `test_runs` (por `started_at`)
    passou; as sem nenhum teste ficam fora do denominador. `null` sem amostra.
  - `human_interventions`: eventos `kind = answer` (perguntas respondidas) das issues do projeto com
    `created_at` no período (não só das mergeadas).
  - `cost_per_merged_usd`: custo de vida inteira das mergeadas (todas as sessões) ÷ quantas têm custo
    conhecido; `null` sem custo.
- **Where time and money go:** por etapa (`plan`, `implement`, `review`), sobre as mergeadas do período
  atual: `time_median_s` (mediana, entre as issues, da soma das durações dos runs da etapa; `null` sem
  Temporal), `cost_median_usd` (mediana do custo da etapa) e `cost_share` (custo da etapa ÷ custo das três
  etapas, somado nas mergeadas). `run_tests` não entra (já não está em `sessions`).
- **About:** `description`, `links` (`linear` = url do projeto, `repo` = `https://github.com/<repo>`),
  `test_command` e `labels` (`projects.trigger_labels`).
- **Recentes:** as 10 issues do projeto com a última atualização mais recente, sem filtro de período, no
  formato da linha de Executions (`assemble.row_json`).
- **Up next:** ver abaixo.

### Up next (Linear ao vivo)

- **Credencial:** a `api` passa a ler `LINEAR_API_KEY` (opcional, `Settings.linear_api_key`). O compose já
  entrega o `.env` aos dois serviços. Sem chave, `up_next` = `{"available": false, "reason":
  "not_configured", "items": []}`. Só leitura: a mesma chave do worker serve.
- **Consulta:** issues do projeto no status `To Do` (`models.STATE_TODO`, `eqIgnoreCase`), primeira página
  de 50, com prioridade, `createdAt`, labels, `history` (para quando entrou no To Do) e `inverseRelations`
  (bloqueios). Só entram as que têm label de gatilho (`Settings.trigger_labels`): são as que a fábrica vai
  pegar, e o `type` vem dessa label, como no `metadata.parse_issue_snapshot`.
- **Ordem:** prioridade (1 urgente … 4 baixa, 0 sem prioridade por último), depois a mais antiga no To Do.
  As 5 primeiras.
- **Item:** identifier, título, url, `type`, `priority` (`value`, `label`), `todo_since` (a entrada mais
  recente em To Do no `history`; sem ela, `createdAt`), `in_todo_s` (calculado na resposta, não no cache)
  e `blocked_by` (`dependencies.unfinished_blockers`: identifier, título, estado, url).
- **Cache:** em memória, por `project_id`, no processo da `api`. Sucesso vale 60 s; falha vale 15 s (o
  Linear fora não recebe uma chamada por requisição). Um `asyncio.Lock` por projeto faz requisições
  simultâneas esperarem a mesma chamada. Prazo de 5 s por chamada (o `LinearClient` usa 30 s).
- **Falha** (rede, timeout, 429, erro GraphQL): `{"available": false, "reason": "unavailable", "items":
  []}`; a rota continua 200. `fetched_at` diz de quando é o dado servido.
- **Efeito colateral:** nenhum no banco ou no Linear (só `query`). O cache é estado do processo, perdido no
  restart. Mais de um worker uvicorn = um cache por processo, aceitável com ~5 projetos.

### Organização do código

- `ui/projects_reads.py`: leituras só leitura que a parte 1 não tem: `projects`, custo das sessões com
  data (para tokens do período e série diária), data do merge por issue, status do primeiro teste por
  issue e datas das respostas por issue.
- `ui/up_next.py`: a query, o parse puro e a classe `UpNext` (client + labels + cache + relógio).
- `ui/projects.py`: montagem pura dos cards e do detalhe (sem I/O).
- `ui/projects_api.py`: `build_projects_router(token, backend, up_next)` com `prefix="/api"`, reusando o
  `UiBackend` da parte 1 e o `bearer_dependency`.

### Testes

- `tests/test_ui_projects_reads.py`, `tests/test_ui_up_next.py`, `tests/test_ui_projects.py`,
  `tests/test_ui_projects_api.py`. Reaproveitam `tests/ui_fixtures.py` sem mudá-lo (helpers novos ficam
  no próprio módulo de teste).
- Casos que importam: banco ausente, Temporal fora, Linear fora/429/timeout, cache (uma chamada para duas
  requisições, nova chamada depois do TTL, falha cacheada por 15 s), projeto vazio, sessão Codex sem custo,
  nenhum `GET` muda o arquivo do banco.

### Docs

- `docs/architecture.md`: subseção "API de leitura da UI (PER-29, parte 2): Projects" com as regras acima
  (período, desempenho, cache do Up next).
- `README.md`: `LINEAR_API_KEY` passa a valer também para a `api` (opcional, liga o "Up next").

## O que fica com quem implementar

- Nomes internos e a divisão fina entre `projects_reads` e `projects`.
- O SQL, desde que só leitura e tolerante a banco antigo.
- Chaves JSON além das fixadas aqui (snake_case).
