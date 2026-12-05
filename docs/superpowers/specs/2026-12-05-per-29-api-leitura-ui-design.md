# PER-29 (parte 1): API de leitura da UI — base, header, saúde, Overview, Executions, detalhe e sessão

Issue: https://linear.app/joao-vitor-zanardo/issue/PER-29 · épica PER-24 · mock no Figma (página "Fluxos").

## Intenção

A UI web da fábrica (épica PER-24) junta numa tela o que hoje está espalhado entre o Temporal UI, o Linear
e o `token_usage.db`. A PER-29 é a camada JSON que o front consome: um grupo de `GET /api/...` por tela.
Ela é dividida em **três planos em sequência** (decisão do usuário), cada um com o seu PR:

1. **Este documento:** base comum + header/saúde + Overview + Executions + detalhe da execução + sessão/log.
2. Projects + Project detail (único ponto que vai ao Linear na hora, com cache curto).
3. Usage.

O plano 1 sozinho já deixa o front montar as telas principais.

## Metas

- Rotas JSON, sem efeito colateral, para: header (janela de 5h do Claude e busca), saúde, Overview,
  Executions (lista e linha expandida), detalhe da execução e sessão (cabeçalho, log paginado por cursor
  e download).
- Tokens sempre em quatro partes (input, output, cache write, cache read), com o custo junto.
- Issue = agregação dos três workflows (plan, implement, review). Issues de antes do deploy (sem search
  attributes ou já fora da retenção do Temporal) aparecem com o que houver.
- Testes com `unittest`, SQLite de fixture e client do Temporal mockado.

## Fora do escopo (deste plano)

- Projects, Project detail e Usage (planos 2 e 3).
- Ações (responder, parar, aprovar merge): PER-53.
- Separar a UI do túnel do ngrok e o login com cookie: PER-30. Aqui só se reaproveita o Bearer.
- SSE. O log ao vivo é por polling com cursor.
- Qualquer mudança em workflow ou activity, portanto sem deploy coordenado.

## Anti-metas

- Duplicar o estado da issue no SQLite (a PER-27 decidiu que o estado fica só no Temporal).
- Um `GET` que escreva no banco, crie arquivo ou migre schema (os stores atuais criam tabela no
  construtor e não podem ser usados para ler).
- Expor o log bruto (`raw_path`) ou qualquer segredo.

## Restrições do projeto

- `httpx` puro, sem SDK; tecnologia nova só com o usuário de acordo. Este plano não adiciona dependência.
- Leituras da UI só por `storage.connect_readonly`; banco ausente (`DatabaseMissing`) = "sem dados".
- Toda rota atrás do mesmo Bearer da `/api/providers` (`FACTORY_API_TOKEN`); sem token, rotas desligadas.
- Docs em português; `README.md` e `docs/architecture.md` atualizados.

## Abordagens consideradas (lista de Executions)

O estado da issue (rodando, aguardando, falhou...) só existe no Temporal; título, tipo, custo e tokens
estão no SQLite. A lista filtra por estado e pagina.

- **A. SQLite primeiro:** pagina `issues` no SQL e consulta o visibility só para a página. Escala melhor,
  mas o filtro por estado acontece depois da paginação (páginas incompletas, total errado).
- **B. Tudo do período em memória (escolhida):** uma listagem do visibility com as execuções de etapa do
  período, agrupada por issue e passada por `derive_issue_view`, cruzada com o SQLite. Filtro, ordenação e
  paginação em Python. Com ~5 projetos são centenas de issues por período: trivial. Paginação e total
  ficam certos e nenhum workflow muda. Se a escala crescer, trocar por A sem mudar o contrato da API.
- **C. Copiar o estado para o SQLite:** contraria a PER-27 e exige mudar workflows. Descartada.

## Design

### Organização do código (novo pacote `software_factory/ui/`)

- `ui/reads.py`: consultas SQL só leitura (`connect_readonly`) que devolvem dataclasses. Tolera banco
  ausente, tabela ausente e coluna ausente (banco antigo), como o `kpis.py` já faz.
- `ui/temporal_reads.py`: lista as execuções de etapa no visibility (`client.list_workflows(query)`),
  converte com `issue_view.stage_execution` e agrupa por `issue_id` (via `stage_for_workflow` do id do
  workflow). Também o ping de saúde.
- `ui/assemble.py`: funções puras que juntam as duas fontes (issue + view + uso), filtram, ordenam,
  paginam e montam os JSON. É a maior parte dos testes.
- `ui/http_api.py`: `build_router(token, backend)` com prefixo `/api`, mesma dependência Bearer da
  `/api/providers` (o `require_token` é extraído para um helper comum em vez de duplicado). Rotas `def`
  (threadpool) para SQLite; as que falam com o Temporal são `async` e levam o SQLite para
  `asyncio.to_thread`. `UiBackend` (dataclass) carrega `db_path`, `log_dir`, `temporal`, `namespace`,
  `temporal_ui_url` e um `clock` injetável (mesmo padrão do `ProvidersBackend`).
- `api.create_app` monta o router quando `settings.api_token` existe; o client do Temporal vem de
  `app.state.temporal` (já criado no lifespan).

### Convenções de resposta

- **Tokens:** sempre `{"input", "output", "cache_write", "cache_read", "total"}` + `"cost_usd"` ao lado
  (`null` quando nenhuma sessão tem custo, ex.: Codex sem preço). Um helper só gera isso.
- **Horas:** ISO 8601 UTC. **Durações:** segundos (número).
- **Identificador na URL:** o `identifier` do Linear (`PER-29`), resolvido em `issues.identifier`; se não
  houver linha (issue sem backfill), aceita o `issue_id` cru.
- **Temporal fora do ar:** as rotas não falham. Devolvem o que o SQLite tem, `state = null` e
  `"temporal_available": false` no corpo; quem mostra o aviso é a saúde.
  Isso cobre só a queda **depois** da subida: o lifespan continua conectando no Temporal na subida e, sem
  ele, a `api` não sobe (decisão do usuário; subir sem o Temporal e reconectar fica para uma issue à
  parte, porque muda o webhook).
- **Banco ausente:** listas vazias, contadores zero, detalhe 404.
- **`run_tests` não entra em custo nem em tokens:** já é assim, porque `sessions` só tem sessões de IA.
  As execuções de teste aparecem só como nós da árvore e como "último teste".

### Rotas

`GET /api/header`
- `window`: a última amostra da janela de 5h do Claude (`session_windows`, provedor `claude`, maior
  `resets_at`; `null` se a janela já virou), com `utilization` (0–1), `resets_at` e `alert` (`>= 0.8`).
  Mesma regra do `TokenStore.latest_window`, reescrita em leitura só leitura.

`GET /api/search?q=`
- Busca em `issues` por `identifier` (prefixo, sem diferenciar maiúsculas) ou `title` (`LIKE %q%`); no
  máximo 10, os atualizados mais recentemente primeiro. Devolve identifier, título, projeto e estado (se o
  Temporal responder).

`GET /api/health`
- `temporal`: `ok`/`unreachable`, por um `count_workflows` barato com timeout curto (~3 s).
- `linear_webhook`: `last_received_at` (`WebhookStore.last_received`) e `recent` (nas últimas 24 h).
- `workspace`: `projects` (contagem em `projects`) e `new` = nenhuma linha em `projects` **e** nenhuma em
  `sessions` (banco ausente também é `new`). Decisão do autor.

`GET /api/overview`
- `needs_you`: perguntas abertas (`events`, `kind=question`, `closed_at` nulo), com identifier, título,
  motivo (`reason`), texto, etapa (pelo `workflow_id`), `waiting_since` (`created_at`), `expires_at`,
  `merge_approval` (`reason == sensitive_merge`), `files` e `comment_id` (para a PER-53).
- `cards`, cada um com `current` e `previous` (semana corrente = últimos 7 dias até agora; anterior = os 7
  antes disso):
  - `active_issues`: issues com alguma execução de etapa aberta em algum momento da janela (início antes do
    fim da janela e fechamento depois do início dela, ou ainda rodando).
  - `merges`: `issue_merges.recorded_at` na janela (cai em `issues.finished_at` quando faltar).
  - `cost`: soma de `sessions.cost_usd` com `recorded_at` na janela, com tokens.
- `active`: tabela das issues em `running`, `waiting` ou `queued` agora: etapa, estado, tentativa (com o
  limite), custo, tokens e última atualização. Mesma montagem da linha de Executions.

`GET /api/executions?state=&type=&period=&from=&to=&page=&page_size=`
- `period`: `today` | `week` (7 dias) | `14d` | `range` (com `from`/`to`, datas ISO). Default `week`.
- A issue entra se a sua **última atualização** cai no período. Última atualização = o maior entre o
  início/fechamento das execuções, `sessions.recorded_at`, `session_logs.finished_at`, `test_runs` e
  `issues.updated_at`.
- Visibility em duas consultas, para o estado e o stepper verem **todas** as execuções da issue, não só
  as do período (decisão do autor):
  1. Quem entra: `WorkflowType IN ('PlanIssueWorkflow','ImplementIssueWorkflow','ReviewIssueWorkflow')
     AND (StartTime >= '<início>' OR CloseTime >= '<início>' OR ExecutionStatus = 'Running' OR
     FactoryOutcome = 'blocked')`. O `blocked` traz as issues na fila, cujo run pode ser antigo.
  2. O histórico delas: todas as execuções de etapa desses issues, por `WorkflowId IN (...)` com os três
     ids de cada issue, em lotes (ex.: 50 issues por consulta).
  Ambas paginadas pelo iterador do SDK, com teto de segurança (ex.: 5000 execuções; acima disso,
  `truncated: true`). Os nomes dos tipos saem das classes, não ficam escritos à mão. Issues do período que
  só existem no SQLite (fora da retenção) entram com `state = null`. A Overview usa a mesma montagem com
  período de 14 dias (cards) mais as issues ativas.
- Filtros: `state` (um ou vários `STATE_*` do `issue_view`), `type` (`issues.type`, sem diferenciar
  maiúsculas). Ordenação: última atualização decrescente. `page` começa em 1; `page_size` default 25,
  máximo 100. Resposta: `items`, `total`, `page`, `page_size`.
- **Linha:** identifier, título, projeto (id e nome), tipo, estado, etapa, `steps` (4, do `IssueView`:
  status, duração, tentativa/limite), custo, tokens e última atualização.
- **Linha expandida** (mesmo item, campos extras, para não exigir uma segunda chamada): por etapa, os tokens
  e o custo (do `IssueUsage`) e a rodada atual (`round` máximo da etapa); o bloco do estado (`hint`
  action/move_to, `waiting_reason`, `outcome`, `activity` só quando rodando, `temporal_status` no
  `legacy`); a pergunta aberta, se houver; a última falha (`events` `kind=failure`, texto); a branch;
  o último teste (`test_runs` mais recente: status, `failing_count`, `failure_summary`, quando); a PR
  (número, url, estado); links (Linear, PR, compare da branch no GitHub `https://github.com/<repo>/compare/
  <default>...<branch>` quando houver repo e branch, e Temporal UI, ver abaixo).

`GET /api/executions/{identifier}` (detalhe)
- Cabeçalho: identifier, título, url, projeto, tipo, épico, `started_at` (`issues.started_at`, ou a
  primeira execução), `running_for` (segundos, se o estado é `running`/`waiting`), estado, etapa,
  tentativa e o bloco de estado da linha expandida.
- Cards:
  - `total_time`: do primeiro início ao último fechamento (ou até agora, se rodando).
  - `tokens`: as quatro partes, mais `cache_read_pct` = cache read ÷ (input + cache write + cache read).
  - `cost`: custo, com `sessions_by_provider` (`{"claude": n, "codex": n}`).
  - `window_share`: fatia da janela de 5h por provedor (`IssueUsage.total.shares`, regra do
    `session_share`); `null` sem amostra (API key).
  - `fix_attempts`: número de sessões com `sessions.activity` em `implement_fix` ou
    `implement_review_fix` (pela activity, não pelo `session_kind`, para contar também as sessões de antes
    da PER-45; o maior `attempt` publicado não sobrevive à retomada).
- `runs`: árvore etapa → execução (um run do workflow, por `workflow_id`+`run_id`, em ordem de início,
  numerado 1..n como "tentativa") → sessões. Cada sessão, de IA (`session_logs` com tokens/custo de
  `sessions` pela mesma `key`) ou de teste (`test_runs`), traz `key`, tipo (`session_kind` ou `run_tests`),
  activity, rodada, provedor, modelo, início, duração, status, tokens+custo (IA) ou exit/falhas (teste) e
  o erro. Sessão em `sessions` sem linha em `session_logs` (antes da PER-25) entra sem log, com o que
  houver. Runs vindos do visibility sem nenhuma sessão também aparecem (status do run). Ordem das sessões:
  início.

`GET /api/sessions/{key}`
- Cabeçalho: issue (identifier, título), etapa, activity, tipo, rodada, provedor, modelo, status,
  início, fim, duração, tokens+custo (IA) ou comando/exit/falhas (teste), skills, arquivos de saída e
  erro. A chave pode ser de `session_logs` ou de `test_runs`.
- **Sessão morta:** status `running` com o arquivo de log sem escrita há mais de 10 min (mtime) vira
  `stale` na resposta (o worker caiu sem fechar o log). O banco não é alterado.

`GET /api/sessions/{key}/log?cursor=`
- `cursor` é o offset em bytes de `read_log` (opaco para o front; default 0). Resposta: `lines` (como estão
  no JSONL: hora, nível, texto), `next_cursor`, `done`. O front repete com `next_cursor` enquanto
  `done` for falso (polling a cada ~2 s, decisão do front). Linhas por chamada limitadas (ex.: 2000;
  `read_log` ganha um `limit` opcional que corta no fim de uma linha e devolve o offset certo).
- Só o log legível (`log_path`); o bruto nunca sai. Caminho fora do `log_dir` → 404 (o `ValueError` do
  `read_log` não vira 500). Sem `log_path` → `lines: []`, `done: true`.

`GET /api/sessions/{key}/log/download`
- Autenticação igual às outras rotas (Bearer): até a PER-30 trazer o login com cookie, o front baixa com
  `fetch` + blob. Nada de token na query string. Decisão do autor.
- O log legível inteiro como `application/x-ndjson` (descomprimido se for `.gz`), em streaming, com
  `Content-Disposition: attachment; filename=<identifier>-<activity>-<key curta>.jsonl`.

### Link do Temporal UI

Barato, então entra só na API (o mock não tem esse link): `Settings.temporal_ui_url` (`TEMPORAL_UI_URL`,
default `http://localhost:8233`). O namespace vem do próprio client (`client.namespace`), sem variável nova:
a conexão continua como está. Link: `<ui>/namespaces/<ns>/workflows/<workflow_id>` do run mais recente da
issue.

### Testes

- `tests/ui_fixtures.py`: monta um SQLite de fixture com os stores de escrita existentes (`TokenStore`,
  `MetadataStore`, `EventStore`, `LogStore`, `WebhookStore`) e arquivos de log num tmp dir, mais um
  `FakeVisibilityClient` com `list_workflows`/`count_workflows` que devolve execuções falsas com
  `typed_search_attributes`.
- Testes por módulo: `test_ui_reads` (inclusive banco ausente e banco antigo), `test_ui_temporal_reads`,
  `test_ui_assemble` (filtros, paginação, estado `null` fora da retenção, cards da semana) e
  `test_ui_api` (TestClient: 401 sem token, rotas sem token configurado não existem, Temporal fora,
  nenhum `GET` muda o arquivo do banco: mtime/hash antes e depois).

### Docs

- `docs/architecture.md`: seção "API de leitura da UI (PER-29)" com as rotas, as regras (última
  atualização, janela da semana, sessão morta, tentativa = run) e a abordagem B. A árvore de `src/` ganha
  o pacote `ui/`.
- `README.md`: `TEMPORAL_UI_URL` e a menção de que a API da UI usa o
  `FACTORY_API_TOKEN`.
- Sem deploy coordenado (nenhum workflow ou activity muda).

## O que fica com quem implementar

- Nomes internos das dataclasses e a divisão exata das funções entre `reads`/`assemble`.
- O SQL de cada leitura, desde que seja só leitura e tolere banco antigo.
- O formato exato das chaves JSON além das convenções acima (snake_case).
