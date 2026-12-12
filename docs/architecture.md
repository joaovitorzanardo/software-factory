# Arquitetura e comportamento

Referência detalhada da software factory (movida do antigo `CLAUDE.md`). Instruções para agentes: `AGENTS.md`.

## Stack

- **Linguagem:** Python 3.12+ (pacote `software_factory` em `src/`, build com setuptools, ambiente com `uv`).
- **Orquestrador:** [Temporal](https://docs.temporal.io/develop/python) (`temporalio` SDK). Cada etapa do fluxo deve ser modelada como workflow/activities.
- **Harness de execução:** Claude Code — é quem efetivamente planeja e implementa as mudanças, invocado a partir das activities do Temporal.
- **Fonte de tarefas:** Linear (issues), recebidas via webhook.
- **HTTP:** FastAPI + uvicorn (servidor de webhooks).
- **Sandbox:** [E2B](https://docs.e2b.dev) (SDK `e2b`, `AsyncSandbox`), template `claude`
  (Claude Code pré-instalado). **Um sandbox por sessão** (planejamento, análise de falha ou correção; cada
  um com orçamento próprio de 55 min), sempre destruído no `finally`. Plano Hobby: ~1h contínua por sandbox — timeouts das activities ficam abaixo disso.
- **Invocação do Claude Code:** CLI headless dentro do sandbox
  (`claude -p --output-format stream-json --verbose`). **Modo de permissão por sessão:** as que
  escrevem código (`implement_plan`, `implement_fix`, `implement_review_fix`, `resolve_conflicts`) rodam com
  `--permission-mode bypassPermissions`, porque `--allowedTools` não libera caminhos protegidos
  (`.claude/`) e em `-p` a escrita neles é negada (confirmado no template `claude`, Claude Code
  2.1.332, em 2026-12-01; o Claude roda como `user`, não root). Em bypass o `--allowedTools` não
  restringe nada: para tirar uma ferramenta, use `--disallowedTools`. Planejamento, análise de falha
  e as lentes da review mantêm `--allowedTools` restrito; a triagem roda sem ferramentas
  (`--tools ""`). Os prompts das sessões em bypass proíbem editar `.claude/settings*.json` e hooks, salvo se a issue pedir. Auth: no máximo uma de
  `ANTHROPIC_API_KEY` (API) ou `CLAUDE_CODE_OAUTH_TOKEN` (assinatura, `claude setup-token`;
  zona cinzenta nos termos para automação em sandbox de terceiro).
  Toda sessão passa pela interface `AIProvider` (`providers/base.py`): a activity escolhe o perfil
  `Access` (só leitura + ferramentas extras, ou escrita) e o provedor monta o comando, instala as
  skills, mede tokens/uso e faz o parse do resultado. Há duas implementações, `ClaudeCodeProvider`
  (`providers/claude_code.py`) e `CodexProvider` (`providers/codex.py`).
- **Modelo por tipo de sessão (PER-51):** cada perfil `Access` leva o tipo da sessão
  (`SessionKind`: `plan`, `implement`, `analyze`, `fix`, `lens_correctness`, `lens_security`,
  `triage`, `review_fix`, `resolve_conflicts`). O `ProviderRegistry` entrega a cada provedor o
  próprio mapa tipo → modelo (`CLAUDE_MODELS`, `CODEX_MODELS`, lidos por
  `providers/session_models.py`), e o provedor resolve o modelo em `model_for` (`--model` no
  Claude, só quando mapeado; `-m` no Codex, com `CODEX_MODEL` de padrão). Um mapa por provedor
  porque o failover troca de provedor na mesma activity. O modelo usado vai para `sessions.model`.
  Sem as variáveis, os comandos são os de antes. O worker loga os mapas na subida e avisa dos
  modelos do Codex sem preço.
- **Config de provedores e credenciais (PER-40):** o provedor primário (`claude`, default, ou `codex`;
  mais `fallback`/`failover`, usados pelo failover da PER-41) fica na tabela `provider_config`
  do SQLite e as credenciais, cifradas com Fernet (`cryptography`, chave mestra
  `FACTORY_CREDENTIALS_KEY`, opcional; chave inválida falha na inicialização), em
  `provider_credentials`, tipos `api_key` ou `account`. A escolha do provedor (`choose_provider`,
  PER-41) e o `ProviderRegistry.build()` (`providers/registry.py`) rodam **no início de cada activity de sessão** (config nova vale na sessão
  seguinte, sem reiniciar). Por provedor, se **qualquer** variável de env dele está definida
  (`ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`, `CODEX_API_KEY`, `CODEX_AUTH_FILE`; duas do mesmo
  provedor falham na inicialização), o banco é ignorado e a credencial é somente leitura
  (`EnvManagedCredential` no set/delete); nenhuma no env **não** falha mais. A credencial e o env
  não secreto do provedor (ex.: `CODEX_HOME`) vão no `envs=` do **comando da sessão**, não no do
  sandbox: `run_tests` e `create_sandbox` não a recebem (`create_sandbox` só valida o provedor).
  Sem credencial utilizável (ausente, `MasterKeyMissing` ou `SecretDecryptError`) a sessão falha com
  `ProviderNotConfigured`, `ApplicationError` não retentável, sem o valor. O worker só loga warning
  (sem valor) se o primário salvo não tem credencial, sem travar a subida. `FACTORY_PROVIDER` foi
  removida: se ainda estiver definida o worker não sobe (`config.py`). Gestão pela CLI
  `software-factory-providers` (`providers/cli.py`; ver "Comandos"); `show` usa o
  `ProviderStore.credential_kind` sem chave e nunca imprime valores. Na inicialização
  (`FactorySettings`) vale no máximo uma das duas opções de auth de cada provedor.
- **Codex CLI (PER-39, segundo provedor):** `codex exec --json --disable plugins -m <CODEX_MODEL>`
  (default `gpt-6.2-sol`), versão fixa `0.173.0` instalada no sandbox por `npm i -g` (no template
  `claude`), com `CODEX_HOME=/home/user/.codex-factory`. Permissão por perfil `Access`: escrita =
  `--dangerously-bypass-approvals-and-sandbox` (e `disallowed_tools` não existe: levanta
  `ValueError`); só leitura = `--sandbox read-only`; plano (`editable_file`/`output_dir`) =
  `--sandbox workspace-write` com `-C` num diretório fora do repo (o Codex escreve em
  `/home/user/plan-out` e o orquestrador copia); o perfil `editable_file` (plano) não tem rede, só
  `output_dir` com `Tool.SHELL` (`-c sandbox_workspace_write.network_access=true`). Com o repo
  somente leitura (análise, lentes), os prompts dizem para rodar os testes com caches em `/tmp`
  (`READ_ONLY_REPO_NOTE`) e não tratar "Read-only file system" como causa da falha. O
  `prepare_sandbox` roda sob o heartbeat da activity (`prepare_with_heartbeat`) e a instalação do
  npm tem 3 tentativas (espera de 5 s). Erro `error` do `codex exec` seguido de `turn.completed`
  (retry interno, não fatal) não falha a sessão; só `turn.failed` ou `error` sem `turn.completed`. Auth:
  `CODEX_API_KEY` (API) ou `CODEX_AUTH_FILE` ou o banco (ver acima); `CODEX_AUTH_FILE` é a cópia do `~/.codex/auth.json` da
  conta ChatGPT, fora do repo; o arquivo e o diretório dele precisam ser graváveis, checado na
  inicialização: o refresh token é de uso único e perdê-lo na gravação desloga a conta). Com `CODEX_AUTH_FILE`, `CodexAuthFile` (`providers/codex_auth.py`)
  é único por worker e renova o token centralmente sob lock (antes de entrar no sandbox), e o
  `finish_session` grava de volta o `auth.json` que o Codex renovou dentro do sandbox (`os.replace`
  atômico). A conta ChatGPT também pode vir do `auth.json` cifrado no banco (`StoredCodexAuth`, tipo
  `account`): o write-back só grava se a credencial ainda for `account` (removida ou trocada por
  `api_key` no meio da sessão, não recria). `CODEX_AUTH_FILE` que sumiu em runtime vira
  `ApplicationError` não retentável. No compose o arquivo vem de um bind mount do **diretório** (ver README). Sessão que bate
  o limite da conta falha com `ApplicationError` não retentável de tipo `ProviderUsageLimit`
  (`usage_limit_error`, `PROVIDER_USAGE_LIMIT` em `base.py`; `check_usage_limit` do provedor); o
  workflow troca de provedor ou espera (ver "Limite de uso (PER-20)" e "Failover entre provedores (PER-41)"). Spike: `docs/codex-cli-spike.md`.
- **Git/PR:** GitHub; o repo alvo é **resolvido por issue** (activity `resolve_repo`, ver "Repo de
  cada issue"), clonado no sandbox com um token de instalação de um **GitHub App**
  (`GITHUB_APP_ID` + `GITHUB_APP_PRIVATE_KEY_PATH`; JWT RS256 com `pyjwt[crypto]`, permissões
  **Contents: Read and write** (push da branch), **Pull requests: Read and write** (abertura da PR)
  e Metadata: Read). O token é restrito ao repo da issue, vale 1h e é renovado com 10 min de margem;
  a instalação do App é a allowlist de repos. As activities pedem o token a um `TokenProvider`
  (repo → token; `GitHubApp.installation_token`) e a API a um `GitHubClients` (repo → `GitHubClient`,
  `github_clients`). API REST do GitHub (`https://api.github.com`) chamada com `httpx` puro
  (`github/client.py`, sem SDK; além de `default_branch`/`get_file`/`find_open_pull`/`create_pull`, `close_pull`, `find_merged_pull` e `delete_branch` para o rollback do cancelamento, e `merge_branches` (`POST /merges`) para atualizar `factory/<ID>` com a branch default).
- **Testes do repo alvo:** `test_command` do `.factory.toml` na raiz do repo alvo (lido da branch
  default), rodado pelo orquestrador no sandbox depois da implementação; exit 0 = verde. A PR só
  abre com verde.
- **Linear API:** só GraphQL (`https://api.linear.app/graphql`, não há REST), chamada com `httpx`
  puro (`linear/client.py`, sem SDK); personal API key em `LINEAR_API_KEY` (worker), com escrita em issues.
- **Review:** skills `requesting-code-review` (lente `correctness`) e `receiving-code-review` (só a
  correção da review) do superpowers 7.0.2, vendorizadas ao lado (MIT); a lente `security` usa prompt próprio.
- **Planejamento:** skill `writing-plans` do superpowers 7.0.0, vendorizada em
  `orchestration/skills/` (MIT) e copiada para `~/.claude/skills/` no sandbox — sem instalar plugin via rede.
- **Correção de testes vermelhos:** skill `systematic-debugging` do superpowers 7.0.2, vendorizada
  ao lado (MIT); `prepare_sandbox` (`write_vendored_skills`) copia tudo que está em `orchestration/skills/`.
- **Aviso de uso da sessão:** email por SMTP com `smtplib` (stdlib, STARTTLS; ex.: Gmail com senha
  de app), opcional (sem `SMTP_HOST` fica desligado). Só com assinatura (`CLAUDE_CODE_OAUTH_TOKEN`,
  `CODEX_AUTH_FILE` ou credencial `account` no banco, de qualquer provedor; só ela gera os eventos de janela): toda sessão (menos `run_tests`) com a janela de 5h em ≥ 80% inicia o
  `UsageAlertWorkflow` com id `usage-alert-five-hour-<resetsAt>` (Claude) ou
  `usage-alert-codex-five-hour-<resets_at>` (Codex) e `ALLOW_DUPLICATE_FAILED_ONLY` (um email por
  janela, sem persistência; um run que falhou deixa a próxima travessia tentar de novo). O Claude lê
  os `rate_limit_event` do stream-json durante a sessão; o Codex só lê o rollout
  (`$CODEX_HOME/sessions/.../rollout-*<thread_id>.jsonl`, eventos `token_count`/`turn_context`)
  **no fim da sessão** (`finish_session`), então o aviso do Codex sai depois dela. Erro no aviso
  nunca derruba a sessão.
  Ao bater o limite, o aviso no Linear é o da PER-20 (horário de retomada); o email continua no
  limiar de 80%.
- **Persistência:** SQLite (`sqlite3`, stdlib) para o uso de tokens das sessões de IA (Claude ou Codex) **e** a
  config/credenciais de provedores (PER-40); arquivo em `TOKEN_USAGE_DB` (default `token_usage.db`, no
  `.gitignore`, o nome não mudou). Premissa de escrita (PER-28): o worker (e a CLI) grava a execução; a `api` grava só a config/credenciais de provedores (PER-40/PER-42) e `factory_state` (hora do último webhook). Escritas por `storage.connect` (WAL, `timeout=30`); as leituras da UI usam `storage.connect_readonly` (`mode=ro`, não cria o arquivo, banco ausente levanta `DatabaseMissing`). Tudo
  no mesmo host e volume local (no compose, o volume `token-data` já é compartilhado com o serviço `api`).
  Schema v5 (`PRAGMA user_version`): coluna `provider` (default `claude`) em `sessions` e
  `session_windows` (v2), `failover_from` em `sessions` (v3, PER-41: o primário pulado por limite,
  `NULL` se a sessão rodou no primário) e, na v4 (PER-45), `session_kind` e `round` em `sessions` mais
  as tabelas `review_rounds` e `issue_merges` e, na v5 (PER-72), `auth_kind` em `sessions` (`subscription`
  ou `api_key`, da credencial do provedor usada na sessão; registro anterior fica `NULL`); colunas adicionadas por `ALTER TABLE` em banco antigo,
  tabelas por `CREATE TABLE IF NOT EXISTS`. Registro anterior à v4 fica com `session_kind`/`round`
  `NULL` (= desconhecido). O comentário de tokens rotula o
  provedor "(Codex)" e a parcela "% da sessão do Codex". **Deploy:** não há downgrade para código
  anterior ao schema v2 (o `INSERT` antigo em `session_windows` falha sem a coluna `provider`).
  **Deploy PER-72:** só schema (coluna nova anulável, `INSERT` nomeia as colunas); nenhuma activity ou
  workflow muda, então não precisa esperar workflows terminarem.
  **Deploy PER-40:** muda a assinatura interna das activities de sessão (sem mudar entradas/saídas) e onde
  a credencial entra no sandbox: só com nenhum `plan-`, `implement-` ou `review-issue-*` rodando. Quem usava
  `FACTORY_PROVIDER=codex`: remover a variável e rodar `software-factory-providers set-config --primary
  codex` antes de subir. **CLI no compose:** o banco do compose é `/data/token_usage.db` (volume
  `token-data`); rodar a CLI no host grava outro `./token_usage.db` que o worker nunca lê (e o
  `CODEX_AUTH_FILE=/codex/auth.json` do `.env` não vale no host). Use `docker compose run --rm -T worker
  software-factory-providers ...` (`-T` deixa o stdin ser redirecionado, ex.: `< ~/.codex/auth.json`).
- **Log das sessões (PER-25):** no mesmo SQLite, `session_logs` (uma linha por sessão de IA, criada `running` no
  início e fechada no fim; `session_key` = `sessions.key`; status `running`/`completed`/`failed`/`timeout`/
  `interrupted`; `log_path`, `raw_path`, `skills`, `outputs`, `error`) e `test_runs` (uma por `run_tests`: comando,
  `exit_code`, `duration_s`, `failing_count`, `failure_summary`, `log_path` e `round`, a tentativa de correção ou rodada da review que o
  workflow informa em `RunTestsRequest.round`; `NULL` = tentativa inicial; `ALTER TABLE` idempotente em banco
  antigo), ambas por `CREATE TABLE IF NOT EXISTS`, sem mexer no `user_version`. As linhas são JSONL legível em `FACTORY_LOG_DIR` (default `session-logs/`
  ao lado do `TOKEN_USAGE_DB`; `FactorySettings.log_dir = None` desliga). Cada provedor converte o próprio
  stream em linhas via `AIProvider.log_formatter()` (`claude_stream.LogFormatter`, `codex_stream.LogFormatter`);
  `_run_session` alimenta writer e formatter no mesmo `on_line` do `TokenMeter`. O log nunca passa pelo payload do
  Temporal e a gravação nunca levanta (o writer se desliga no primeiro `OSError`; chamadas ao `LogStore` ficam em
  `try/except` + `asyncio.to_thread`; o fim roda até o fim mesmo com um segundo cancelamento, e a exceção da
  sessão continua a que sobe). Sem `log_dir`, nem `session_logs` nem `test_runs` ganham linha. Os formatters
  devolvem o texto inteiro; o writer redige e só depois corta em 500 caracteres (um segredo no limite não
  sobra pela metade). A redação usa só `AIProvider.secret_values()` (credenciais, sem o `CODEX_HOME`) mais os
  padrões. **Para a PER-29 (reaproveita `redact_log`):** o bruto guarda JSON dentro de string JSON, com aspas
  escapadas (`\"refresh_token\": \"...\"`), então todo padrão de redação novo precisa tratar a forma
  escapada; e uma linha `running` cujo arquivo não recebe escrita há tempo (mtime velho) deve ser tratada como
  sessão morta (worker caiu sem fechar o log), não como sessão ao vivo. **Leitura ao vivo (PER-28):**
  `orchestration/log_reader.read_log(log_dir, path, offset) -> LogChunk(lines, next_offset, done)` lê a partir
  de um offset em bytes e devolve só as linhas completas (até o último `\n`), já como `dict` (linha inválida é
  pulada, mas conta no offset). Quando o `.jsonl` some (o worker trocou pelo `.gz`, inclusive entre a checagem
  e a abertura), cai no `.jsonl.gz` com o mesmo offset (bytes descomprimidos) e `done=True`; sem nenhum dos
  dois, chunk vazio e `done=True`. Recusa com `ValueError` offset negativo e caminho (ou symlink) fora do
  `log_dir`. Serve também ao `.raw.jsonl`. Na `api`, `Settings.log_dir` vem de `FACTORY_LOG_DIR` com o mesmo
  default do worker (`config.default_log_dir`). A API dos logs fica para a PER-29; retenção não existe (sem
  limpeza).
- **Front (PER-31):** SPA React + Vite servido como estático pelo FastAPI no app privado; consome só `/api/*`, com polling (cursor no log) e gráficos em CSS/SVG. Roteamento com react-router, testes com Vitest + Testing Library, fontes por `@fontsource` (Inter e Roboto Mono). Detalhes em `AGENTS.md` › Stack definida.


## Estrutura

```
frontend/src/       # PER-55: SPA React (Vite)
  api/              # cliente fetch (`/api/*`, 401 notificado; `ApiError` traz `status`, `code` e `detail`) e `usePolling`; `types.ts` tem só os tipos compartilhados
  pages/            # uma pasta por tela (`overview`, `executions`, `execution-detail`, `projects`, `project-detail`, `usage`, `settings`), com a página, os componentes e o `types.ts` que só ela usa; `App.tsx` só tem a linha da rota. O que duas telas usam vai para `components/` ou `api/types.ts`; uma tela não importa de outra. A Overview (PER-58) consulta `/api/overview` e `/api/health` a cada 30 s (não para sem issue rodando, para perguntas novas aparecerem), porque `/api/overview` pode levar 20 s com o Temporal lento e `usePolling` aborta a chamada anterior. A Usage (PER-65) lê `/api/usage` e `/api/usage/issues` com os filtros na URL (`useFilterParams`), polling de 30 s, e desenha as barras em CSS em `pages/usage/StackedBar`, sem biblioteca de gráfico. A Executions (PER-59) lê `/api/executions` com filtros, período, `sort` e página na URL (`useFilterParams` + `?sort=cost`), `page_size` 25, polling de 30 s enquanto houver issue `running`/`waiting`/`queued` na página (5 min sem), e expande uma linha por vez com `Stepper`, `StateBlock` e `MetaLine`; o `Disclosure` é base em `components/`. O detalhe da execução (PER-60) lê `/api/executions/{ref}` e a sessão selecionada em `/api/sessions/{key}` a cada 5 s enquanto a issue roda, espera ou está na fila (30 s nos outros estados); a sessão fica em `?session=` (padrão: a que roda, senão a última); o card 5h segue a sessão selecionada (PER-31, decisão 5); "← All issues" volta para `location.state.from`; As ações (PER-62) chamam `POST /api/executions/{ref}/answer|stop|approve-merge` por `api/actions.ts` e `api/useActionRunner` (botão `busy`, toast Saved/Error com Retry, recarga em 409); Stop sempre confirma (`StopDialog`) e só existe no detalhe; Approve merge abre `ApproveMergeDialog` no detalhe e na Overview; Answer da Overview e da linha expandida abre o detalhe com `state.focus = "answer"`; a pergunta respondida some localmente até o webhook fechá-la. `settings` é a tela AI providers (PER-66): `useProviders` lê `/api/providers` por polling e grava ordem e failover de forma otimista, numa fila (um PUT por vez, com Undo); o painel Manage (PER-67) testa a conexão (`POST /test`), troca para API key (`PUT /credential` + teste) e mostra os avisos de expirada/falha pelo `status_reason`; Reconnect, Sign in again e o login do card desconectado chamam o `onSignIn`, que a `SettingsPage` passa aos dois cards e despacha pelo provedor. O login do Codex (PER-68) abre `CodexSignInDialog`: `useCodexSignIn` faz `POST /api/providers/codex/signin`, consulta o GET a cada `interval` s (sem sobrepor; para em estado terminal, em erro de rede até o Retry e ao fechar) e cancela com `DELETE`; O login do Claude (PER-69) abre `ClaudeSignInDialog`: `useClaudeSignIn` faz `POST /api/providers/claude/signin`, abre a `url` numa nova aba pelo gesto do usuário e manda o código colado em `POST …/signin/{id}/code` (um por vez; `invalid_code` mantém o fluxo, `expired`/404/`failed` o encerram e o "Reopen sign-in page" refaz o POST); o mesmo diálogo aceita o token de `claude setup-token` em `PUT /credential` + `POST /test` (teste com `auth_error` apaga a credencial e mostra o erro); Cancel, Esc e desmontar mandam `DELETE` do fluxo. Código e token ficam só no campo (`type="password"`) e no corpo da requisição. `SignInDialog` (com `Spinner`, `SignInConnected` e `DoneButton`) e `SignInStep` servem aos dois logins. O `message` da API nunca aparece.
    # `projects/` (PER-63) lista os cards de `/api/projects`; busca (`?q=`) e ordenação (`?sort=asc`) são feitas no front, os demais filtros vão à API; período padrão de 14 dias
    # `project-detail/` (PER-64) lê `/api/projects/{id}?period=14d` (período fixo, sem seletor) com polling de 30 s; Recent issues usa `IssueTable` + `StageProgress`; "Review follow-ups" fica de fora (sem dado na API)
    # `execution-detail/` (PER-61): log da sessão em `SessionLog`: `useSessionLog` pagina `/api/sessions/{key}/log?cursor=` a cada 2 s (página cheia busca de novo na hora; para em `done`, que já cobre a troca para o `.gz`); abas (ERROR → Error; INFO, RUN, WARN → Info), busca, Pause e Copy ficam no cliente; Download é o link de `/log/download`
  components/       # componentes base (PER-56) e de pipeline (PER-57: `StageProgress`, `StatusLine`, `Stepper`, `StateBlock`, `MetaLine`), com `pipeline.ts` como único lugar das regras de estado; página de exemplo em `/components`
  auth/             # cookie de sessão pelo formulário de token e o aviso de 401
  shell/            # casca: sidebar, header, medidor de uso, busca, layout, rotas e ícones do Figma
  styles/           # tokens do Figma (`tokens.css`) e CSS global
src/software_factory/
  __init__.py         # __version__
  __main__.py         # entrypoint (script `software-factory`): carrega .env, conecta o Temporal uma vez e sobe dois uvicorn no mesmo loop (`run_servers`)
  api.py              # create_app(): app público (túnel) com /webhooks/linear e /health; create_private_app(): app privado (UI_PORT, só local) com todo /api/* (providers, UI, sessão)
  config.py           # Settings (webhook + API de provedores) e FactorySettings (worker) lidas de env
  http_auth.py        # PER-30: auth_dependency(token) (Bearer ou cookie factory_session) e build_session_router (/api/session)
  storage.py          # connect(path): SQLite com WAL e timeout=30, usado pelo token_store e pelo config_store; connect_readonly(path): mode=ro, DatabaseMissing se o banco não existe
  ui/                 # PER-29: API de leitura da UI (GET /api/...), só leitura
    reads.py          # consultas SQL por connect_readonly (issues, uso, eventos, testes, sessões, janela); tolera banco/tabela/coluna ausente
    temporal_reads.py # visibility: list_issue_runs (duas consultas), runs_for_issue(s), ping; TemporalUnavailable
    collect.py        # collect(): junta SQLite e visibility (Temporal fora → temporal_available=False)
    assemble.py       # funções puras: build_items, parse_period, select, paginate, row_json/expanded_json, run_tree, detail_cards, Overview
    http_api.py       # build_router (/api, Bearer FACTORY_API_TOKEN), UiBackend; rotas header/health/overview/executions/search/sessions
    projects_reads.py # parte 2: SQL só leitura de projetos (projects, custo das sessões com data, merge, primeiro teste, respostas)
    up_next.py        # parte 2: "Up next" do Linear (UP_NEXT_QUERY, parse_up_next, UpNext com cache 60 s/15 s, up_next_json)
    projects.py       # parte 2: funções puras project_cards/cost_series e project_detail
    projects_api.py   # parte 2: build_projects_router (/api/projects, /api/projects/{project_id})
    usage_reads.py    # parte 3: load_sessions (recorded_at no período), total_costs, merged_between, review_rounds_between, questions_between, question_reasons_between
    usage.py          # parte 3: funções puras da Usage (resolve_period com 30d, UsageFilter, cards, by_project, by_kind, token_mix, options, issue_rows)
    usage_texts.py    # PER-70: textos por regra da Usage (drivers por issue, summary, notes)
    usage_http.py     # parte 3: build_usage_router (/api/usage e /api/usage/issues), montado ao lado do router da UI
    actions_api.py    # PER-53: build_actions_router (POST /api/executions/{ref}/answer, /approve-merge e /stop); só o app privado; escreve no Linear
  linear/
    client.py         # LinearClient: POST GraphQL com httpx; erros → ApplicationError (retentável ou não)
    actions.py        # PER-53: escrita no Linear fora de activity (id determinístico do comentário, reply idempotente, status, Paused)
    signature.py      # validação HMAC do Linear-Signature + anti-replay
    events.py         # LinearIssue, should_process (filtro por label), should_implement/should_review, should_unblock, should_cancel (+ `CANCELED_STATE_TYPE`), should_pause, parse_issue,
                      # CommentReply e parse_reply (reply de comentário → HumanAnswer)
    webhook.py        # POST /webhooks/linear; cancelamento e pausa primeiro; handle_issue inicia o PlanIssueWorkflow, o ImplementIssueWorkflow, o
                      # ReviewIssueWorkflow ou, em issue concluída, o UnblockDependentsWorkflow; handle_reply envia o signal human_answer aos workflows de planejamento, implementação e review
  notify/
    email.py          # EmailSettings (SMTP_*, ALERT_EMAIL_*, ALERT_TIMEZONE), build_usage_alert_email, send_email
  github/
    app.py            # GitHubApp: JWT RS256 + token de instalação por repo, em cache com 10 min de margem
    client.py         # GitHubClient: REST com httpx (default_branch, get_file, find_open_pull, create_pull, merge_branches...);
                      # TokenProvider e GitHubClients/github_clients (um client por repo)
  providers/
    base.py           # AIProvider (Protocol), Access/Tool/SessionKind (read_only, write, no_tools: sessão sem ferramentas, usada na triagem), SessionMeter, UsageMonitor, redact
    session_models.py # parse_model_map (CLAUDE_MODELS/CODEX_MODELS → SessionKind → modelo), unpriced_codex_models, format_models
    claude_code.py    # ClaudeCodeProvider: comando `claude -p`, prepare_sandbox, parse_result/parse_session_result,
                      # stop_session (pkill); SKILLS_DIR, BYPASS_PERMISSIONS
    claude_stream.py  # stream-json do Claude: TokenMeter (tokens, custo, modelo, janela) e UsageWatcher (rate_limit_event → UsageAlert)
    codex.py          # CodexProvider: comando `codex exec --json` por perfil Access, instalação, finish_session (rollout + write-back do auth.json), check_usage_limit
    codex_stream.py   # JSONL do Codex: TokenMeter, UsageWatcher (token_count do rollout → UsageAlert), parse_result/parse_session_result, usage_limit
    codex_auth.py     # CodexAuthFile: cópia do auth.json da conta ChatGPT, renovação central sob lock e write-back
    credentials.py    # CredentialKind (api_key/account), Credential, EnvCredentials (credenciais do env, no máximo uma por provedor)
    secrets.py        # SecretBox (Fernet), SecretDecryptError
    selection.py      # choose_provider, ProviderChoice: provedor elegível pela config e pelos limites (PER-41)
    limit_store.py    # ProviderLimitStore (SQLite: provider_limits, o limite atual de cada provedor), ProviderLimit
    config_store.py   # ProviderStore (SQLite: provider_config e provider_credentials cifradas), ProviderConfig, MasterKeyMissing
    test_store.py     # ProviderTestStore (SQLite: provider_tests, o último teste de conexão de cada provedor), ConnectionTest
    connection_test.py  # test_connection (chamada leve direto no provedor, sem renovar o auth.json), mask, fingerprint, credential_text
    status.py         # provider_view (pura): ProviderStatus e ProviderView a partir de credencial, último teste, janela e limite
    http_api.py       # build_router (/api/providers, Bearer FACTORY_API_TOKEN), ProvidersBackend
    registry.py       # ProviderRegistry: config, credential (env vence o banco), build, resolve() por sessão; EnvManagedCredential
    cli.py            # software-factory-providers: show, set-config, set-credential, delete-credential
  orchestration/
    models.py         # dataclasses de entrada/saída (PlanIssueInput, Blocker, UnblockInput, UnblockResult, PlanRequest, CommitPlanRequest,
                      # MoveIssueRequest, PlanResult, CloneBranchRequest, ImplementRequest, TestRunResult,
                      # CommitImplementationRequest, PullRequestRequest, ImplementResult e, do loop de correção,
                      # FixAttempt, Clarification, SessionResult, Denial, AnalyzeRequest, FixAnalysis, FixRequest, CommentRequest,
                      # HumanAnswer, UsageAlert, UsageReportRequest, do repo por issue RepoTarget,
                      # RepoResolution, CloneRepoRequest, RunTestsRequest, BranchRequest, AttachLinkRequest, do cancelamento RollbackResult e CancelResult,
                      # da pausa PauseResult, SyncResult (+ SYNC_*), ResolveConflictsRequest e ConflictResolution), STATE_* e OUTCOME_*
    activities.py     # SandboxActivities: create_sandbox, clone_repo, generate_plan, commit_plan,
                      # clone_branch, implement_plan, analyze_failure, implement_fix, run_tests,
                      # commit_implementation (commit de merge se há MERGE_HEAD), stop_session (encerra a IA antes do
                      # checkpoint de sessão interrompida), resolve_conflicts, kill_sandbox;
                      # perfis plan_access/ANALYZE_ACCESS/WRITE_ACCESS; _run_session (sessão do provedor + aviso de uso + registro de tokens e `auth_kind`);
                      # _run_session_or_checkpoint (checkpoint `wip` da sessão cancelada por shutdown do worker); RESUME_NOTE
    interruptions.py  # InterruptionPolicy, INTERRUPTION_POLICIES (WORKER_DOWN, WORKER_SHUTDOWN), SessionInterruption, classify, execute_session
    usage.py          # usage_alert_workflow_id
    notify_activities.py  # NotifyActivities.send_usage_alert; UsageAlertNotifier (inicia o workflow, dedup)
    usage_alert_workflow.py  # UsageAlertWorkflow: envia o email de 80% da sessão (retry do Temporal)
    token_usage.py    # TokenCounts, WindowSample, SessionUsage, session_share,
                      # StageUsage/IssueUsage, render_usage_comment, stage_for_workflow, token_usage_comment_id
    token_store.py    # TokenStore (SQLite), SessionRecord, ReviewRoundRecord; tabelas `sessions`, `session_windows`,
                      # `review_rounds` (record_review_round) e `issue_merges` (record_merge)
    kpis.py           # KPIs de consumo (PER-45), só leitura: issue_kpis, summarize, cost_by_kind, render e a CLI
                      # `software-factory-kpis` (main)
    session_log.py    # PER-25: LogLevel/LogEntry, redact_log, JsonLines, SessionTrace (skills e arquivos), finish_line,
                      # SessionLogWriter (JSONL ao vivo + bruto, gzip no fim, nunca levanta) e TestOutputLog (cabeça + cauda)
    log_store.py      # LogStore (SQLite): tabelas `session_logs` e `test_runs`, SessionStatus/TestRunStatus
    log_reader.py     # PER-28: read_log/LogChunk, leitura do log ao vivo por offset em bytes (troca para o .gz); `limit` de linhas (PER-29)
    webhook_store.py  # PER-28: WebhookStore (SQLite), tabela `factory_state` (hora do último webhook)
    event_store.py    # PER-18: EventStore (SQLite), tabela `events`; fecha perguntas no `record` (EventKind/EventLevel/QuestionReason ficam em `models.py`)
    event_activities.py   # EventActivities.record_event
    event_reporting.py    # helper dos workflows: record_event/record_failure (30 s, 3 tentativas; gravar nunca derruba o workflow)
    metadata.py           # PER-26: query do Linear, ProjectSnapshot/IssueSnapshot, fetch_issue_snapshot, pull_number
    metadata_store.py     # MetadataStore (SQLite): tabelas `projects` e `issues`
    metadata_activities.py  # MetadataActivities.record_issue/record_pull
    metadata_reporting.py   # helper dos workflows: record_issue/record_pull (gravar nunca derruba o workflow)
    metadata_backfill.py    # CLI `software-factory-backfill` (main, backfill, BackfillReport)
    issue_state.py        # PER-27: chaves dos search attributes `Factory*`, publish_* (upsert), plan_outcome, register_search_attributes
    issue_view.py         # PER-27: derive_issue_view/stage_execution (função pura), IssueView, Step, STATE_*
    token_activities.py   # TokenUsageActivities.token_usage_report (lê o SQLite e devolve o texto do comentário, `render_usage_comment`)
                          # e stage_spend (gasto da execução atual, `TokenStore.run_usage`, para o orçamento da PER-49)
    budget.py         # regras puras do orçamento por etapa (PER-49): over_budget, budget_question, budget_label
    failure_signature.py  # assinatura da falha dos testes (PER-49): failed_test_names, failure_signature;
                          # failure_summary (PER-25: "<teste>: <linha de erro>" para `test_runs`)
    token_reporting.py    # publish_token_usage: helper dos workflows (report → upsert_comment; falha só loga)
    linear_activities.py  # LinearActivities: move_issue (muda o status por nome, no time da issue),
                          # unfinished_blockers (bloqueadores abertos da issue), post_comment, upsert_comment (cria ou edita pelo id), attach_link (anexa a URL à issue, sem duplicar), create_issue, create_sub_issue (em Backlog, filha da mãe) e create_blocks_relation (idempotentes,
                          # com UUID gerado pelo cliente)
    review_activities.py  # ReviewActivities(sandbox): review_pull (duas lentes que gravam JSON; triagem sem ferramentas só com achado ambíguo;
                          # da rodada 2 em diante revisa só o delta e pula a security sem superfície de risco), implement_review_fix
    review_prompts.py     # prompts da review (lentes, triagem, correção), CORRECTNESS_PATH/SECURITY_PATH, REVIEW_DIR, FINDING_DETAIL_CAP
                          # e sensitive_files (SENSITIVE_PATTERNS continua importável daqui, mas mora em review_scope.py)
    review_scope.py       # funções puras do escopo da rodada seguinte (PER-46): open_findings, RISK_PATTERNS, RISK_FILES,
                          # SENSITIVE_PATTERNS/is_sensitive e a decisão de rodar ou pular a lente de security
    review_triage.py      # LensReport/LensFinding, parse_lens_report, mechanical_decision (minor, herança fix/issue e
                          # régua da rodada seguinte), fix_allowed (rejeitado não vira fix na rodada seguinte),
                          # parse_triage, default_summary e build_report
    sessions.py       # SessionWorkflow: base compartilhada (sessões, perguntas, espera de resposta, `_sync_branch`/`_conflict_session`) do implement e do review;
                      # `_target` (RepoTarget) preenchido pelo `run` antes de qualquer sessão
    repos.py          # regras puras: repo_from_url, linked_repos, pinned_repos, pin_url, parse_factory_config
    repo_activities.py    # RepoActivities(linear, clients).resolve_repo: pin > link do projeto, + .factory.toml
    repo_resolution.py    # resolve_target (helper dos workflows: resolve_repo; problema → post_comment e falha) e
                          # repo_problem_comment
    github_activities.py  # GitHubActivities: plan_exists, pull_request_info, open_pull_request, merge_pull_request, rollback_branch (fecha a PR aberta de factory/<ID> e apaga a branch; idempotente),
                          # merged_pull (URL da PR mergeada de factory/<ID>) e sync_branch (merge da default em factory/<ID> no GitHub)
    cancellation.py   # CANCEL_WORKFLOW_PREFIX ("cancel-issue"), PAUSE_WORKFLOW_PREFIX ("pause-issue"), is_cancellation, raise_if_cancelled,
                      # render_cancel_comment, render_pause_comment
    cancel_activities.py  # CancelActivities(temporal).stop_issue_workflows: cancela plan/implement/review da issue e espera fecharem
    cancel_workflow.py    # CancelIssueWorkflow (id cancel-issue-<id>): parar → resolver repo → rollback → comentário
    pause_workflow.py     # PauseIssueWorkflow (id pause-issue-<id>): parar → comentário → tokens (sem tocar no GitHub)
    workflow.py       # PlanIssueWorkflow: resolve o repo → retomada (PR aberta/mergeada, plano) → In Planning → sandbox → clone → plano → commit → kill (finally) → tamanho do plano → [proposta de divisão] → In Progress
    plan_split.py     # regras puras da divisão (PER-50): plan_size, exceeds, proposed_parts, parse_split_answer, sub_issue_id e os textos
    implement_workflow.py # ImplementIssueWorkflow: resolve o repo → plano existe? → sync da default → sandbox → clone da branch → implementa →
                      # testes → (verde: push → PR → In Review; vermelho: loop analisar → planejar → corrigir)
    review_workflow.py # ReviewIssueWorkflow: In Review → resolve o repo → (sync da default → review → corrige) em loop → follow-ups → merge squash → Done
    skills/writing-plans/, skills/systematic-debugging/, skills/requesting-code-review/, skills/receiving-code-review/  # vendorizadas do superpowers (SKILL.md + LICENSE)
    dependencies.py   # regras puras de dependência entre issues: unfinished_blockers, blocker_completion_times,
                      # blocked_comment_id, render_blocked_comment, COMPLETED_STATE_TYPE
    unblock_workflow.py # UnblockDependentsWorkflow (id unblock-dependents-<id>): planeja os dependentes liberados
    dispatch.py       # KIND_PLAN/IMPLEMENT/REVIEW, ISSUE_WORKFLOWS, issue_workflow_id, start_issue_workflow, start_unblock_workflow
                      # (usado pelo webhook e pela reconciliação), start_cancel_workflow, start_pause_workflow
    reconcile.py      # regras puras: pending_issue (status → etapa) e trigger_time
    reconcile_activities.py # ReconcileActivities(linear, temporal, task_queue): list_pending_issues,
                            # list_unblocked_dependents, start_missed_workflow
    reconcile_workflow.py   # ReconcileIssuesWorkflow (id reconcile-issues), iniciado no startup do servidor
    worker.py         # entrypoint `software-factory-worker`
tests/                # unittest; payloads.py tem fixtures no formato do Linear
  parallel.py         # `python3 -m tests.parallel`: divide a suíte em N processos unittest (só stdlib)
  temporal_env.py     # SharedTemporalTestCase: servidor de teste do Temporal por classe; termina no fim de cada teste os workflows que ele iniciou; isolated_client() para cancelamentos com activity em voo
```

## Webhook do Linear

- Gatilho do planejamento: issue com label `Feature` ou `Bug` (case-insensitive) que (a) entrou em
  `To Do` (`update` com `stateId` em `updatedFrom` e `data.state.name == "To Do"`), ou (b) foi
  criada com a label, ou recebeu a label (`updatedFrom.labelIds`), fora de status do tipo `backlog`
  ou `triage` (`data.state.type`; `NOT_READY_STATE_TYPES` em `events.py`). Issue em Backlog espera:
  é planejada quando entra em `To Do`. Mover de volta para `To Do` dispara o `PlanIssueWorkflow` de
  novo, que **retoma** em vez de replanejar se `factory/<ID>` já tem PR ou plano (ver "Pausa").
- **Dependências (PER-14):** o `PlanIssueWorkflow` checa os bloqueadores (relações `blocks` do Linear,
  `unfinished_blockers`) **antes** de `resolve_target` e de qualquer `move_issue`. Com bloqueador não
  concluído, faz `upsert_comment` (id `sha256("blocked:" + issue_id)`, `blocked_comment_id`) listando-os,
  devolve `PlanResult(blocked=...)` e não planeja; a issue fica em `To Do`. Só `state.type ==
  "completed"` libera; `canceled` continua bloqueando. Gatilho do desbloqueio: `update` com `stateId`
  em `updatedFrom` e `data.state.type == "completed"` (`should_unblock`), **sem exigir label** (o
  bloqueador pode ser qualquer issue); inicia o `UnblockDependentsWorkflow` com id
  `unblock-dependents-<issue.id>` (rodando → `duplicate`; Temporal fora → 503), que acha os
  dependentes em `To Do`, com label de gatilho e sem outro bloqueador aberto, e inicia o
  planejamento de cada um via `start_missed_workflow` com `skew_tolerance=False`: compara com o
  `completedAt` exato do bloqueador, sem tolerância (a reconciliação do startup mantém
  `CLOCK_SKEW_TOLERANCE`). A `LINEAR_API_KEY`
  precisa enxergar o(s) time(s) das issues bloqueadoras. Mudar a sequência do `PlanIssueWorkflow`
  exige deploy sem nenhum `plan-issue-*` rodando.
- **Divisão (PER-50):** depois do commit do plano, se a issue foi para `In Planning` e o plano passa
  de `FACTORY_SPLIT_MAX_TASKS` tarefas (default 8) ou `FACTORY_SPLIT_MAX_FILES` arquivos distintos
  (default 20; `0` desliga cada um; estritamente maior), a issue **não** vai para `In Progress`. Os
  limites são do ambiente do worker e chegam ao workflow no `RepoTarget.split_limits` (como
  `confirm_sensitive_files`) e ao prompt do plano (`PlanRequest.split_limits`), que pede ao planejador
  a seção `## Divisão proposta` (`### Parte N: título` + `Tarefas: 1, 2` + escopo). Tarefas são os
  cabeçalhos `### Task N`/`### Tarefa N`; arquivos, os caminhos das linhas `Create:`/`Modify:`/`Test:`
  (ou `Criar:`/`Modificar:`/`Teste:`) sem `:linha`. Seção ausente ou inválida (tarefa repetida,
  faltando ou inexistente, menos de 2 partes) cai num agrupamento guloso das tarefas que respeita os
  limites; se isso der uma parte só (uma tarefa enorme), segue para `In Progress` sem perguntar. A
  pergunta usa o `_ask` (signal `human_answer`, que o webhook já manda para `plan-issue-*`); a
  primeira palavra da resposta decide: `dividir` cria as sub-issues, `seguir` implementa tudo nesta
  issue, outra coisa repete a pergunta. Sair de `In Planning` durante a espera para sem mover
  (`PlanResult.stopped`). Com `dividir`: `create_sub_issue` para cada parte (id
  `sha256("split:<mãe>:<n>")`, filha da mãe, com projeto e labels dela, em Backlog — em `To Do` a
  factory começaria antes das relações existirem; time sem status `backlog` falha), `attach_link` do
  repo em cada uma, `create_blocks_relation` em cadeia (parte N bloqueia N+1), `move_issue` de cada
  uma para `To Do` (a primeira é planejada; as outras esperam o fluxo da PER-14) e um comentário na
  mãe. Essas etapas são idempotentes e usam `SPLIT_STEP_RETRY` (20 tentativas, até 2 min entre
  elas); se ainda assim falharem (ou o erro não for retentável), o motivo vira uma nova pergunta e
  `dividir` de novo completa o que faltou sem duplicar. Cabeçalhos dentro de blocos cercados
  (```` ``` ````/`~~~`) não contam como estrutura do plano. A mãe fica em `In Planning` com o plano completo em `factory/<ID>`; voltá-la para `To Do`
  implementaria o plano inteiro (retomada). **Deploy PER-50:** muda a sequência do `PlanIssueWorkflow`
  (activities novas e a pergunta antes de `In Progress`) — drene antes, sem nenhum `plan-issue-*`
  rodando.
- Gatilho da implementação: `update` com `stateId` em `updatedFrom` e `data.state.name ==
  "In Progress"` (case-insensitive), em issue com label de gatilho. Evento que adiciona a label
  **e** muda o status dispara só o planejamento.
- Gatilho da review: `update` com `stateId` em `updatedFrom` e `data.state.name == "In Review"`
  (case-insensitive), em issue com label de gatilho. Ordem de despacho: **cancelamento** > **pausa** > planejamento > implementação > review > desbloqueio.
  Inicia o `ReviewIssueWorkflow` com id `review-issue-<issue.id>`.
- **Cancelamento (PER-22):** `update` com `stateId` em `updatedFrom` e `data.state.type ==
  "canceled"` (`should_cancel`), em issue com label de gatilho (inclusive se a label foi adicionada no
  mesmo evento: o cancelamento vence). Inicia o `CancelIssueWorkflow` com id `cancel-issue-<issue.id>`
  (rodando → `duplicate`; Temporal fora → 503). Sequência: `stop_issue_workflows` (cancela
  `plan-/implement-/review-issue-<id>` rodando, antes mandando o signal `stop_requested` (PER-27), e espera todos fecharem, com heartbeat) →
  `resolve_repo` (chamado direto, não `resolve_target`: sem repo resolvido não comenta "não sabe em
  qual repo trabalhar" nem falha, só relata que não limpou o repo) → `rollback_branch` (fecha a PR
  aberta de `factory/<ID>` e apaga a branch; sem force; branch inexistente = 404 ou 422 com
  "Reference does not exist", outro 422 é erro) → `post_comment` com `render_cancel_comment` (etapas
  interrompidas por rótulo: Planejamento, Implementação, Review; workflow que fechou sozinho entre o
  `describe` e o `cancel` não entra) → `publish_token_usage` (só se algo foi parado). Falha de
  `resolve_repo` ou `rollback_branch` (depois do retry) não derruba o workflow: vira o motivo de "Não
  limpei o repo" e o comentário e os tokens saem igual. **PR já mergeada não é revertida:** o rollback só
  a relata ("a branch default **não** foi revertida") e apaga a branch. **Sem comentário** quando nada
  rodava e o rollback não desfez nada (`RollbackResult.changed` falso). Os workflows existentes
  propagam o cancelamento: `is_cancellation` re-lança em `failure_message`, `publish_token_usage` e ao
  redor de `attach_link`; o `kill_sandbox` do `finally` ainda roda. As activities que escrevem no
  GitHub (`commit_plan`, `commit_implementation`, `open_pull_request`, `merge_pull_request`) usam
  `ActivityCancellationType.WAIT_CANCELLATION_COMPLETED` e vão em `try/finally:
  raise_if_cancelled()`: com WAIT, a activity que termina depois do pedido de cancelamento devolve o
  resultado e o workflow seguiria adiante. Cancelamento durante um merge bem-sucedido deixa a PR
  mergeada e a issue **não** vai para `Done`; o comentário diz que a PR já estava mergeada. Código de
  workflow que importa `models` de módulo também importado fora do sandbox usa
  `workflow.unsafe.imports_passed_through()` (como `cancellation.py`), senão `isinstance` em
  dataclasses quebra e a workflow task repete para sempre. **Guardas de status:** os moves de fim de
  etapa só saem do status da etapa (`from_state`), para não sobrescrever `Canceled` nem disparar a
  etapa seguinte: `implement` → `In Review` só de `In Progress` (pulado: PR aberta, sem mover); `plan`
  → `In Progress` só de `In Planning` quando foi ele quem moveu a issue `To Do → In Planning` (issue
  planejada a partir de outro status move sem guarda: risco residual). **Limitação:** o webhook
  perdido com o servidor fora **não** é reconciliado (a reconciliação do startup não cobre
  cancelamento): implementação e review param na próxima checagem de status, sem rollback; o
  planejamento não checa status e termina (commita o plano), mas a guarda do move final não tira de
  `Canceled` a issue que ele tinha movido para `In Planning`. **Deploy:** a
  mudança altera comandos dos workflows existentes; só com nenhum `plan-issue-*`,
  `implement-issue-*` ou `review-issue-*` rodando.
- **Pausa e retomada (PER-36):** `update` com `stateId` em `updatedFrom` e `data.state.name ==
  "Paused"` (case-insensitive, `STATE_PAUSED`; `should_pause`), em issue com label de gatilho
  (vence o planejamento no mesmo evento). Inicia o `PauseIssueWorkflow` com id
  `pause-issue-<issue.id>` (rodando → `duplicate`; Temporal fora → 503): `stop_issue_workflows`
  (o mesmo do cancelamento; manda `stop_requested(paused)` em vez de `canceled`) → se parou algo, `post_comment` (`render_pause_comment`: etapas
  interrompidas, `factory/<ID>` e PR mantidas, pergunta pendente descartada, mover para `To Do`
  para retomar) e `publish_token_usage`. Não resolve repo nem toca no GitHub; nada fica rodando
  durante a pausa (sem estado guardado: contador de tentativas, clarificações e pergunta pendente
  se perdem; vale o último checkpoint empurrado). O status `Paused` precisa existir no time (tipo
  `started` ou `backlog`, nunca `canceled`/`completed`); a pausa não move a issue, então não é
  validado. **Retomada:** o `PlanIssueWorkflow`, depois de `unfinished_blockers` e
  `resolve_target` e antes de `In Planning`, olha o GitHub: PR aberta de `factory/<ID>`
  (`pull_request_info`) → move `To Do → In Review` (`from_state=To Do`); senão PR mergeada
  (`merged_pull`) → só comenta que a issue já foi entregue, sem mover; senão plano commitado
  (`plan_exists`) → move `To Do → In Progress`. Movida, comenta "retomou ... na <etapa>"; fora de
  `To Do`, só loga. Nesses casos devolve `PlanResult(resumed=<status>)` (ou `delivered=<url>`) e
  não cria sandbox; o webhook do move inicia a etapa. Para replanejar uma issue já planejada,
  apague `factory/<ID>`. Webhook de `Paused` perdido não é reconciliado (como o cancelamento).
- **Sync de `factory/<ID>` com a branch default:** `_sync_branch` (`SessionWorkflow`) roda no
  `ImplementIssueWorkflow` depois de `plan_exists` e antes da implementação, e no
  `ReviewIssueWorkflow` em toda rodada, antes de clonar o head (depois de `pull_request_info` e da
  pergunta de travamento; se mergeou algo, busca a PR de novo, porque head e merge-base mudaram).
  Roda sempre, não só depois de pausa. Activity `sync_branch` (`POST /merges` com
  `base=factory/<ID>`, `head=<default>`, mensagem `merge: <default> em factory/<ID>`; 201 →
  `merged`, 204 → `up_to_date`, 409 → `conflict`; outros 4xx sem retry), com
  `WAIT_CANCELLATION_COMPLETED` + `raise_if_cancelled()`. Conflito → `_conflict_session` num
  sandbox próprio: `clone_branch` com `full_history=True` (sem `--depth`), `resolve_conflicts`
  (fetch da default pela URL autenticada, `git merge --no-commit --no-ff origin/<default>`, Claude
  em bypass para resolver os marcadores, depois confere `--diff-filter=U` vazio, nenhum
  `<<<<<<<`/`>>>>>>>` nos arquivos que estavam em conflito e o merge ainda em andamento ou já com a
  default como ancestral; 35 min, sem retry) e `commit_implementation` (com `MERGE_HEAD` commita
  mesmo sem diff: commit de merge com dois pais; push sem force, com `ls-remote`). Os testes não
  rodam aqui (a sessão seguinte roda). Sessão que falha ou deixa conflito, ou conflito de novo
  depois de uma resolução empurrada, vira pergunta (`_ask`, rótulo "Conflito de merge ..."); a
  resposta tenta o sync de novo; issue que sai do status na espera para (`OUTCOME_STOPPED`). Os
  tokens da sessão de conflito contam na etapa do workflow que a chamou. **Deploy:** muda a
  sequência do plan, implement e review: só sem nenhum `plan-`, `implement-` ou `review-issue-*`
  rodando.
- Gatilho da resposta: `Comment` `create` com `parentId` (reply na thread) numa issue; `handle_reply`
  envia o signal `human_answer` aos workflows `plan-issue-<issue.id>`, `implement-issue-<issue.id>` **e** `review-issue-<issue.id>`,
  ignorando `NOT_FOUND` em cada um (o que não tem pergunta pendente ignora o signal); algum aceitou →
  `{"status": "accepted"}`; nenhum rodando ou comentário fora de thread → `ignored`; outro erro → 503.
  O webhook do Linear precisa dos recursos **Issues** e **Comments**.
- Eventos ignorados retornam 200 para o Linear não reenviar.
- `handle_issue` inicia o `PlanIssueWorkflow` com id `plan-issue-<issue.id>` (ou o
  `ImplementIssueWorkflow` com id `implement-issue-<issue.id>`, ou o `ReviewIssueWorkflow` com id
  `review-issue-<issue.id>`); se já houver um rodando responde
  `{"status": "duplicate"}`; se o Temporal estiver fora, 503 (o Linear reenvia).
- **Repo de cada issue:** `resolve_repo` (activity) devolve `RepoResolution(target=RepoTarget(repo,
  test_command))` ou `RepoResolution(problem=...)`. Ordem: (1) **pin**: anexo da issue com URL
  `https://github.com/<owner>/<repo>/tree/factory/<...>` (vence o projeto; pins de dois repos =
  problema); (2) o **único** repo do GitHub entre os links dos Resources do projeto do Linear (dedup
  sem diferenciar maiúsculas; zero ou mais de um = problema; issue sem projeto = problema); (3) o
  `.factory.toml` da **branch default** desse repo (nunca de `factory/<ID>`), chave obrigatória
  `test_command` (string não vazia). 4xx do GitHub vira problema; 5xx/rate limit propagam (retry).
  Cada workflow resolve **uma vez** (`resolve_target`, em `repo_resolution.py`) e passa o `RepoTarget`
  em todo request de activity que toca o repo: o `PlanIssueWorkflow` **antes** do primeiro
  `move_issue` (a issue fica em `To Do`); o `ImplementIssueWorkflow` e o `ReviewIssueWorkflow` logo
  depois da checagem de status (issue fora do status não resolve). Com problema, `resolve_target`
  posta na issue (`post_comment`, id `workflow.uuid4()`) o comentário "**software-factory não sabe em
  qual repo trabalhar.**" com o motivo e como corrigir, e falha o workflow sem retry
  (`ApplicationError(non_retryable=True)`); para tentar de novo, a pessoa corrige o link ou o
  `.factory.toml` e dispara a etapa de novo.
- O workflow hoje **gera o plano** com a skill `writing-plans` e o **commita** em
  `docs/superpowers/plans/<IDENTIFIER>.md` na branch `factory/<IDENTIFIER>` (push feito pela
  activity `commit_plan`; o Claude só tem permissão `Edit` nesse arquivo, sem `Bash`). Se a branch
  já existir no remoto com outro conteúdo, falha sem force push. Limite de uso no `generate_plan`
  espera o reset e repete num sandbox novo, sem contar as 2 tentativas.
- O `ImplementIssueWorkflow` confere que a issue segue em `In Progress` (senão encerra), checa o
  plano via API do GitHub antes de criar sandbox (sem plano → move para `In Planning`), clona
  `factory/<IDENTIFIER>` (`--depth 50`, para a análise ver o histórico recente), roda o Claude em bypass
  (`implement_plan`, 30 min, sem retry; o prompt termina com a **autoreview**, PER-48: com os testes
  verdes, a sessão revisa o próprio diff, `git diff <commit que criou o plano>..HEAD` (a sessão não edita o plano), sem subagente,
  pelos critérios do `requesting-code-review/code-reviewer.md` do `skills_dir` do provedor e pelo
  `SECURITY_CHECKLIST`, o mesmo da lente de segurança; corrige Critical e Important com TDD e deixa
  os Minor como estão), roda o `test_command` (`run_tests`; timeout de 10 min =
  vermelho) e destrói o sandbox. **Token:** `clone_repo` e `clone_branch` clonam com o token **fora**
  do `origin` (URL autenticada com `$GITHUB_TOKEN` só em `envs=` do comando de clone; depois
  `git remote set-url origin` sem token, também em retry); `commit_plan` e `commit_implementation`
  fazem `ls-remote` e push pela URL autenticada com um token **pedido de novo** ao `TokenProvider`
  naquela activity (não dependem do token do clone). Defesa parcial: o push roda no mesmo sandbox em
  que o Claude teve `Bash`, então o token deve ser tratado como exposto (o alcance é um repo, por até 1h). Commit/push do orquestrador
  (`commit_plan`, `commit_implementation`) rodam com `-c core.hooksPath=/dev/null`. Falha (não interrupção, ver "Sessão interrompida") da sessão inicial (`implement_plan`) falha o workflow.
  Verde: push (`commit_implementation`, sem force push; falha se o Claude não mudou nada e não houve
  negativa; devolve o HEAD empurrado), abre a PR `factory/<ID>` → branch default (reaproveita PR
  aberta) e move para `In Review`.
- **Sessão bloqueada:** as sessões que escrevem código devolvem `SessionResult` (`parse_session_result`:
  resumo do evento `result` limitado a `SESSION_SUMMARY_CAP = 3000` caracteres e com tokens redigidos,
  e as negativas de `permission_denials` como `Denial(tool, path)`, caminho relativo ao repo; a negativa
  vem mesmo com o subtipo `success`). Sessão com negativa (mesmo com testes verdes) ou com testes
  vermelhos sem nenhuma mudança (HEAD == commit clonado) está **bloqueada** (`SessionOutcome.blocked`):
  o parcial vira checkpoint `wip: tentativa <n> de <ID> (edição negada)` (sem PR) e o workflow pergunta
  no Linear com etapa, ferramenta, caminho, resumo, saída dos testes e como destravar. A resposta roda
  **uma** sessão igual (mesmo plano de correção, ou de novo `implement_plan` com as clarificações), não
  uma rodada de `MAX_FIX_ATTEMPTS`; novo bloqueio pergunta de novo; a resposta zera o contador. Na
  review, a correção da review bloqueada pergunta e a resposta leva a uma nova rodada (zera
  `fix_rounds`). Cada `FixAttempt` leva o resumo, as negativas e se a sessão mudou algo para a próxima
  análise.
- **Loop de correção (vermelho):** em vez de falhar, repete analisar → planejar → corrigir → testar
  até ficar verde. Cada sessão tem seu sandbox: análise (`analyze_failure`, skill
  `systematic-debugging`, escreve `analysis.md`, `plan.md` e, se precisar, `question.md` em
  `/home/user/fix`, fora do repo) e correção (`implement_fix` + `run_tests` + commit; `implement_fix` faz a mesma autoreview, sobre o
  diff da correção, com BASE = `HEAD` antes da primeira mudança). Sessão
  vermelha faz push de checkpoint `wip: tentativa <n> de <ID> (testes vermelhos)` em
  `factory/<ID>` (sem force push); a PR só abre com verde. Só as `ATTEMPTS_IN_PROMPT = 3` últimas
  tentativas vão para o prompt (análise truncada em 3000 caracteres). Prompts proíbem
  apagar/pular/enfraquecer testes e mudar o `.factory.toml`. **Deploy da autoreview:** mudança só de
  prompt, que não altera activity nem a sequência dos workflows; não precisa esperar `plan-`,
  `implement-` ou `review-issue-*` em voo. `implement_review_fix` e `resolve_conflicts` ficam sem
  autoreview.
- **Falha de sessão alimenta o loop:** `implement_fix` que falha (erro, timeout) vira tentativa
  vermelha com saída `implement_fix falhou: <msg>`, com checkpoint `wip: ... (correção falhou)` de
  melhor esforço no mesmo sandbox; `analyze_failure` que falha registra a tentativa
  `análise falhou: <msg>` e reanalisa. Ambas contam para `MAX_FIX_ATTEMPTS`; o limite de uso da
  conta não conta (espera o reset, ver "Limite de uso (PER-20)"). Falhas de
  `create_sandbox`, `clone_branch`, commit e `post_comment` ainda falham o workflow.
- **Sessão interrompida (PER-19):** queda do worker (o heartbeat para: `ActivityError` com
  `TimeoutType.HEARTBEAT`; `START_TO_CLOSE` continua sendo falha) ou parada planejada (SIGTERM: a
  activity termina com `ApplicationError(type="SessionInterrupted")`) não é falha nem tentativa. As
  sessões `implement_plan`, `implement_fix`, `analyze_failure` e `run_tests` rodam por
  `execute_session` (`interruptions.py`), que transforma a interrupção em `SessionInterruption`
  segundo `INTERRUPTION_POLICIES` (detecção, espera, aviso, contador); cancelamento nunca é
  interrupção. No `SessionWorkflow`, `_with_interruptions` repete a sessão inteira num sandbox novo
  depois do checkpoint de melhor esforço: `stop_session` (encerra a IA; falha = sandbox expirado,
  pula o commit) e commit `wip: <etapa> de <ID> (sessão interrompida)` antes do `kill_sandbox`. A
  análise e os testes antes da review não commitam (repo descartável / só leitura). Interrupções não
  contam para `MAX_FIX_ATTEMPTS` nem `MAX_REVIEW_ROUNDS`; depois de `MAX_INTERRUPTIONS = 3` seguidas
  na mesma sessão, pergunta no Linear antes de repetir (a resposta zera só esse contador; mover a
  issue para fora do status para). Na parada planejada, o worker trata SIGTERM/SIGINT com
  `graceful_shutdown_timeout` de 20 s; depois o SDK cancela as sessões, que encerram a IA e fazem
  commit e push elas mesmas (`wip: implementação|correção de <ID> (sessão interrompida)`) dentro do
  `stop_grace_period: 90s` do compose. Matar o worker sem SIGTERM cai no heartbeat timeout. Os
  prompts mandam conferir `git log`/`git status` e continuar dos commits `wip`. Desde a PER-20,
  `review_pull`, `implement_review_fix`, `generate_plan` e `resolve_conflicts` também passam pelo
  helper. **Deploy PER-19:** muda a sequência do `ImplementIssueWorkflow` e do `ReviewIssueWorkflow` e
  registra a activity `stop_session`: só sem `implement-issue-*` ou `review-issue-*` rodando.
- **Limite de uso (PER-20):** sessão que bate o limite de uso da conta, em qualquer etapa
  (planejamento, implementação, análise, correção, resolução de conflito, review e correção da
  review), espera o reset e se repete sozinha. **Detecção:** o Claude lê o stream-json
  (`claude_stream.usage_limit`: sessão sem `result` de sucesso **e** `rate_limit_event` com
  `status: "rejected"` depois da última resposta da API (`assistant`) ou texto de limite no `result`; `resets_at` do `|<epoch>` do texto ou do
  `resetsAt` da janela rejeitada) e `ClaudeCodeProvider.check_usage_limit` levanta
  `ProviderUsageLimit`, também quando o comando sai com erro; o Codex já levantava. O erro leva
  o motivo nos `details` (`reason`, PER-44): `five_hour` e `seven_day` pela janela rejeitada (com
  duas, a de maior `resetsAt`; `seven_day*` → semanal) ou pelo texto ("weekly" → semanal),
  `api_credit` quando o `result` diz "Credit balance is too low" ou um `assistant` traz
  `error: "billing_error"` (sem reset; um evento rejeitado ainda valendo vence), `unknown` no
  resto. O `assistant` sintético do CLI (`isApiErrorMessage`/`model: "<synthetic>"`) não apaga o
  evento rejeitado. No Codex, `primary` cheia → 5h, `secondary` → semanal. O aviso no Linear cita
  o motivo ("janela de 5 horas", "limite semanal", "o crédito de API … acabou"). **Política:** `USAGE_LIMIT` em
  `INTERRUPTION_POLICIES` (`interruptions.py`), pelo tipo do erro, de qualquer provedor, contador
  próprio `usage_limit` (não usa `MAX_INTERRUPTIONS`). Desde a PER-41 a espera sai de
  `usage_limit_step` (ver "Failover entre provedores (PER-41)"): até o menor reset entre os
  provedores bloqueados, `max(resets_at + USAGE_LIMIT_MARGIN (2 min) - agora, USAGE_LIMIT_MIN_WAIT (15 min))`;
  `resets_at` ausente ou além de `USAGE_LIMIT_MAX_AHEAD` (8 dias; ex.: milissegundos) = espera
  indefinida em intervalos de `CREDIT_RETRY_INTERVAL`. Cada espera com reset posta um aviso no Linear ("limite de uso atingido", id `workflow.uuid4()`) com o horário de
  retomada no fuso `ALERT_TIMEZONE` (`RESUME_TIMEZONE`, resolvido no import; sem dados de fuso, UTC; `%H:%M` no mesmo dia,
  `%d/%m %H:%M` em outro) e como parar. A espera é um timer durável em fatias de
  `ANSWER_POLL_INTERVAL` (1 h), conferindo o status da etapa a cada fatia (também no fim, antes do sandbox novo): mover a issue para fora
  para o workflow (`OUTCOME_STOPPED`; no planejamento, `PlanResult.stopped`) sem criar sandbox.
  **Teto:** depois de `MAX_USAGE_LIMIT_WAITS = 3` esperas seguidas com reset na mesma sessão, o 4º limite
  pergunta no Linear em vez de esperar (a resposta zera o contador e repete); planejamento de issue
  que não foi para In Planning não confere status durante a espera e falha nesse teto. Limite não
  conta para `MAX_FIX_ATTEMPTS` nem `MAX_REVIEW_ROUNDS`. **Checkpoint `wip`** só nas sessões que
  escrevem código (implementação, correção, correção da review); análise, resolução de conflito
  (merge pela metade não vai para a branch), `generate_plan` (o push é do `commit_plan`) e
  `review_pull` (só leitura) só repetem. O `PlanIssueWorkflow` herda de `SessionWorkflow` e ganha o
  signal `human_answer` (o webhook sinaliza `plan-issue-<id>` também). **Deploy PER-20:** muda a
  sequência do `PlanIssueWorkflow`, do `ImplementIssueWorkflow` e do `ReviewIssueWorkflow`: drenar
  antes, sem nenhum `plan-issue-*`, `implement-issue-*` ou `review-issue-*` rodando.
- **Estado do limite por provedor (PER-44):** tabela `provider_limits(provider PK, reason,
  resets_at, detected_at)` no `TOKEN_USAGE_DB` (`providers/limit_store.py`, `ProviderLimitStore`),
  com o último limite de cada provedor. Só `SandboxActivities._run_session` grava e limpa: grava
  quando `check_usage_limit` levanta `ProviderUsageLimit` (provedor = o da sessão) e limpa quando a
  sessão termina sem erro, apagando só o limite com `detected_at <= início da sessão` (uma sessão
  em paralelo que começou antes do limite não o apaga). `resets_at` ausente, passado ou além de
  `USAGE_LIMIT_MAX_AHEAD` é gravado como `NULL`: ativo até uma sessão terminar sem limite (como o
  crédito zerado). `active(provider, now)` devolve o limite se `resets_at` é `NULL` ou ainda não
  passou (é a consulta da PER-41). Falha do banco ao gravar ou limpar vira warning e não muda o
  resultado da sessão. **Deploy PER-44:** sem restrição (só activities).
- **Failover entre provedores (PER-41):** a escolha do provedor sai do `registry.resolve()` (só o
  primário) e vai para `choose_provider` (`providers/selection.py`, pura): elegíveis são o
  `primary` e, com `failover`, o `fallback` se tiver credencial utilizável (`MasterKeyMissing` e
  `SecretDecryptError` contam como sem credencial; o primário sem credencial ainda falha com
  `ProviderNotConfigured`). Vence o primeiro elegível sem limite ativo; o primário sempre tem
  preferência e volta a ser usado assim que o limite dele deixa de valer. Um limite vale até o
  `resets_at` ou, sem ele (crédito zerado), por `CREDIT_RETRY_INTERVAL` (30 min, `providers/base.py`)
  desde `detected_at`; depois disso o provedor é testado de novo, então crédito zerado no primário
  não prende a factory no fallback. **Início de cada sessão:** `SandboxActivities._session_provider`
  lê config e `provider_limits` e devolve `SessionProvider(provider, failover_from)`; a sessão grava
  `failover_from` no `SessionRecord`. Sem nenhum elegível (limites gravados por outras issues),
  `create_sandbox` e as activities de sessão levantam o mesmo `ProviderUsageLimit` (com o motivo e o
  reset do primeiro bloqueado), sem gravar limite novo; no workflow, `_create_sandbox` transforma
  esse erro em `SessionInterruption(USAGE_LIMIT)`, em todas as etapas (o planejamento passou a usar
  `_create_sandbox`). **No workflow:** a política `USAGE_LIMIT` tem `consults_providers`; o
  `_with_interruptions` chama a activity `provider_availability` (o provedor que falhou conta como
  bloqueado pelo próprio erro, mesmo se o limite não foi gravado) e `usage_limit_step` decide:
  com provedor elegível, repete a sessão já (failover, a partir do checkpoint `wip`, sem aviso no
  Linear e sem contar no teto; se a sessão seguinte bate o limite de novo no provedor do qual o
  failover fugiu, o limite não chegou ao banco e o workflow espera o reset dele em vez de repetir
  sem parar); sem nenhum e todos com reset, espera o menor reset (conta no teto
  `MAX_USAGE_LIMIT_WAITS`); se algum bloqueado não tem reset, espera `min(menor reset,
  CREDIT_RETRY_INTERVAL)` sem teto, sem perguntar no Linear e com um aviso só por pausa ("tento de
  novo às … e a cada 30 min"). Com mais de um bloqueado, o aviso diz que nenhum provedor
  configurado tem crédito. O failover só dispara com `ProviderUsageLimit`: queda do worker, 5xx,
  timeout e sessão quebrada seguem o fluxo de antes. Failover e espera não contam em
  `MAX_FIX_ATTEMPTS` nem `MAX_REVIEW_ROUNDS`. `--resume` (PER-35) fica fora. **`stop_session`** (o
  checkpoint) encerra o processo de todos os provedores que consegue construir, porque a sessão
  pode ter rodado no fallback. **Deploy PER-41:** muda a sequência do `_with_interruptions` (activity
  nova depois de um limite) e o `PlanIssueWorkflow` passa a usar `_create_sandbox`: drenar antes, sem
  nenhum `plan-issue-*`, `implement-issue-*` ou `review-issue-*` rodando (sem `workflow.patched`).
- **API de provedores (PER-42):** `providers/http_api.py` monta em `create_private_app` o router
  `/api/providers` só quando `FACTORY_API_TOKEN` (32+ caracteres; comparada com
  `hmac.compare_digest`) está definida; sem ela as rotas não existem (404). Rotas: `GET` (config +
  cada provedor), `PUT /config`, `PUT|DELETE /{id}/credential` e `POST /{id}/test`. Usa o mesmo
  `ProviderRegistry` (env vence banco; credencial do env responde 409) e lê `session_windows`
  (`TokenStore.latest_window`: maior `resets_at`, depois maior utilização; vazia se a janela já
  virou), `provider_limits` (`ProviderLimitStore.active`) e a tabela nova
  `provider_tests(provider PK, tested_at, ok, auth_error, message, account, plan, fingerprint,
  error_code, http_status)` (as duas últimas da PER-74, migradas por `ALTER TABLE` idempotente)
  (`providers/test_store.py`). O status sai de `provider_view` (`providers/status.py`, pura): sem
  credencial (ou ilegível: chave mestra ausente/errada, com `error`) → `disconnected`; teste da
  **mesma** credencial (impressão digital sha256 de 16 hex; para a conta do Codex, do
  `account_id`/`sub`, porque o `auth.json` muda a cada renovação) que falhou → `expired` se 401/403,
  senão `test_failed`; senão `connected`. `expires_at` gravado no passado (token do sign-in do Claude,
  cerca de 1 ano) também dá `expired`, antes de olhar o teste; sem data (credencial colada, conta do
  Codex), "expirada" vem só do teste. Corpos validados à mão (o 422 padrão do FastAPI ecoaria o segredo);
  respostas só levam a máscara; mensagens do teste passam por `redact()`, trocam o valor literal da
  credencial e levam no máximo `error.message` cortado em 300 caracteres. **Teste de conexão direto
  no servidor, sem Temporal:** é interativo e de segundos (`httpx`, timeout 15 s); uma activity
  obrigaria a API a esperar um workflow. Endpoints: `GET api.anthropic.com/v1/models` (`x-api-key`),
  `GET api.anthropic.com/api/oauth/profile` (Bearer + `anthropic-beta: oauth-2025-04-20`; conta em
  `account.email`, plano de `has_claude_max`/`has_claude_pro` ou `organization.organization_type`; se o perfil
  recusa, como um token de `claude setup-token` sem esse escopo, confere em `/v1/models` com o mesmo
  Bearer, sem conta nem plano),
  `GET api.openai.com/v1/models` (Bearer) e, para a conta ChatGPT, conta e plano do `id_token` e
  `GET chatgpt.com/backend-api/wham/usage` (Bearer + `ChatGPT-Account-Id`). 403 sem corpo JSON (página de bloqueio, ex.: Cloudflare) é
  `test_failed`, não `expired`. Os endpoints de conta não
  foram conferidos com credenciais reais (spike da Task 1 do plano pendente). **A API nunca renova o
  `auth.json` do Codex:** o lock do `CodexAuth` é por processo e renovar aqui correria contra o
  worker e queimaria o refresh token; access token vencido devolve `ok` com aviso e o worker renova
  na próxima sessão. No compose, o `api` monta `./secrets/codex:/codex` como o worker, porque com o
  token ligado ele valida o `CODEX_AUTH_FILE` na subida. **Deploy PER-42:** sem restrição (nenhum
  workflow nem assinatura de activity muda).
- **Sign-in dos provedores pela API (PER-43):** quatro rotas novas no mesmo router (mesmo Bearer):
  `POST /{id}/signin` (abre o fluxo: Claude devolve `{signin_id, method: "oauth_code", url,
  expires_at}`; Codex, `{signin_id, method: "device_code", url, user_code, interval, expires_at}`),
  `GET /{id}/signin/{signin_id}` (estado; no Codex faz o poll do device code),
  `POST /{id}/signin/{signin_id}/code` (só Claude, corpo `{code}` = `código#state`; Codex responde
  404) e `DELETE /{id}/signin/{signin_id}` (204). Estados: `pending`, `connected`, `expired`,
  `denied`, `failed` (+ `message`); `connected` traz também `provider`, a view do `GET /api/providers`
  já com conta e plano. Código recusado: 400 `{detail: {state: "pending", error: "invalid_code",
  message}}` e o fluxo continua `pending`. Credencial do env: 409 e sem chave mestra: 503, como no
  `PUT /credential` (mesmas mensagens, checadas **antes** de falar com o provedor). Rede e qualquer
  status inesperado do provedor (5xx, 429, o 404 do Claude etc.) ao abrir o fluxo ou trocar o código:
  502 com mensagem fixa mais o diagnóstico seguro (status HTTP ou tipo do erro, nunca o corpo), e o
  fluxo segue `pending`; 404 no `usercode` do Codex diz "login por device code não habilitado";
  no poll do Codex vira `pending` com `message`. Corpos validados à mão (422 sem ecoar o código).
  **Fluxo em memória, perdido num restart:** `PendingSignIns` (`providers/signin.py`) guarda um fluxo
  por provedor (um novo `POST /signin` substitui o anterior; id antigo dá 404) com `asyncio.Lock`
  por fluxo. Toda operação roda sob esse lock: o poll em paralelo chama o provedor uma vez, o
  `interval` do Codex é respeitado (consulta mais rápida volta `pending` sem rede) e estado terminal
  fica em `outcome` (GET repetido não grava nem testa de novo). Antes de gravar, a rota confere sob o
  lock que o fluxo ainda é o atual: um fluxo substituído ou cancelado durante a chamada responde 404
  e nunca grava. Fluxo terminado ou expirado fica consultável por `RETENTION` (10 min). O sign-in
  que conecta grava a credencial `account` (substitui até uma `api_key`) com `expires_at`
  (Claude: `now + expires_in`; Codex: `NULL`, o worker renova) e roda o teste de conexão, gravando em
  `provider_tests`; o estado `connected` é guardado logo após a gravação e falha (ou exceção) do teste
  não o muda. O "agora" da API vem de
  `ProvidersBackend.clock` (testes injetam um relógio). A API grava um `auth.json` novo no Codex mas
  nunca o renova. Origem dos client IDs e endpoints (CLI 2.1.335 e `codex-rs` `rust-v0.173.0`): seção
  "Sign-in dos provedores (PER-43)" abaixo. **Deploy PER-43:** sem restrição (nenhum workflow nem
  assinatura de activity muda).
- **Campos prontos para a UI de provedores (PER-74, PR 4):** tudo em `providers/`, sem tocar em
  `api.py`, `ui/`, `selection.py` nem `activities.py`. Textos para a UI em inglês; `message`/`detail`
  seguem em português e o front usa os códigos.
  - Teste de conexão: `ConnectionTest` ganha `error_code` (`rejected`: 401/403 com JSON ou
    `auth.json` inválido; `network`: `httpx.HTTPError`; `blocked`: 403 sem JSON; `provider_error`:
    outro não 2xx; `None` quando ok, inclusive o access token vencido do Codex) e `http_status`. No
    `account` do Claude, o fallback de `/profile` para `/v1/models` continua decidido por
    `auth_error` e vale o resultado da segunda chamada. Linhas gravadas antes da migração leem
    `null`.
  - View (`provider_view`, `status.py`): `status_reason` (`StatusReason`) segue a precedência do
    `status`: `credential_expired` (`expires_at <= now`, com `expired_at = expires_at`),
    `test_rejected` (teste com `auth_error`, `expired_at = tested_at`), `test_failed` (sem
    `expired_at`). `renewal` sai da credencial, sem tocar em `codex_auth.py`: `auto` para conta do
    Codex, `expires` com `expires_at`, senão `null`. `env_var` vem de `EnvCredentials.var_name`
    (mesma precedência de `for_provider`) e só aparece com credencial do ambiente.
    `account_display` mascara a parte local (sem `@`, devolve como veio) e `plan_label` tira o
    prefixo `claude_` e acrescenta `plan`.
  - Resumo e impacto (`providers/task_summary.py`, puro): `tasks`, `connector` e `disconnect_impact`. `connector` também traz `can_toggle`: sem o outro provedor conectado o failover aparece como indisponível e só pode ser desligado. Muda só a resposta da API, sem restrição de deploy.
    **Decisão:** desconectar o primário não muda `choose_provider` nem `activities.py`; a API só
    informa o impacto. O failover só cobre limite de uso e, sem credencial, a sessão falha no
    `build`; por isso o primário sem credencial dá `tasks.state = "stopped"` mesmo com failover
    ligado, e `disconnect_impact` do primário nunca promete mover as tarefas. `tasks` usa
    `choose_provider` com os limites ativos do primário e do fallback e `ProviderRegistry.usable`,
    que tem o mesmo critério de `activities._usable` (duplicado porque a API não importa o worker).
    `disconnect_impact` é `null` sem credencial ou com credencial do ambiente (o DELETE dá 409).
    O conector sempre fala em "usage limit".
  - Erros com código: as rotas levantam `http_api.ApiError(status, error, detail)`, e o router usa
    `route_class=_ErrorRoute` (um `APIRoute` que devolve `{detail, error}`), sem mexer em `api.py`.
    A `HTTPException` comum (o 401 de `auth_dependency`) não é capturada e mantém `{detail}`.
    Códigos: `unknown_provider`, `env_managed`, `master_key_missing`, `undecryptable`,
    `no_credential`, `invalid_body`, `provider_unavailable`, `signin_not_found`,
    `code_not_supported` e `invalid_code` (com o `detail` em dicionário de antes).
    `SignInResult.error` (constante, nunca segredo) vai no corpo do sign-in: `expired`, `denied`,
    `provider_error`, `provider_unavailable`, `unexpected_response`, `network`, `env_managed`,
    `master_key_missing`, `invalid_credential`; `None` em `pending` normal e `connected`.
  - **Deploy PER-74 (PR 4):** sem restrição (nenhum workflow nem assinatura de activity muda; a
    coluna nova de `provider_tests` só é lida e gravada pela `api`).
- **Orçamento por etapa (PER-49):** `_with_interruptions` chama `_check_budget` antes de cada
  execução do corpo (inclusive depois de interrupção ou failover). Ele lê, pela activity
  `stage_spend` (30 s, 3 tentativas), o custo conhecido e a maior fatia da janela de 5h entre os
  provedores das sessões desta execução (soma das fatias de cada sessão, para não contar o que
  outros workflows ou o usuário gastaram entre elas) (`workflow_id` + `run_id` no `TokenStore`; custo `None`, como
  no Codex, conta 0). Estoura com `custo >= limite_usd × blocos` ou `fatia >= limite_fatia × blocos`
  (`budget.py`); aí pergunta no Linear (`_ask`, rótulo `budget_label`) e cada resposta soma um bloco
  (`_budget_blocks`, começa em 1) e confere de novo, sem rodar sessão no meio. Os limites
  (`FACTORY_BUDGET_PLAN_USD`/`_IMPLEMENT_USD`/`_REVIEW_USD`, defaults 1/2/5, e
  `FACTORY_BUDGET_WINDOW_PERCENT`, default 50; `0` desliga cada um) chegam no `RepoTarget.budget`
  pelo `resolve_repo`. Sem limite ligado para a etapa, sem `state` ou com id de workflow sem etapa,
  não chama a activity. Falha ao ler o gasto só gera warning e a sessão segue. Escopo: a execução,
  não a issue — tirar a issue do status e devolver recomeça o orçamento.
- **Estagnação (PER-49):** `run_tests` grava em `TestRunResult` os testes vermelhos
  (`failed_test_names`: pytest, unittest, go, jest/vitest) e a assinatura
  `nomes#sha256[:12]` das linhas de erro normalizadas (sem números, endereços `0x`, caminhos `/tmp/`;
  sem linha de erro, as últimas 20), calculada sobre stdout + stderr inteiros; timeout usa o texto
  fixo `TIMEOUT_SIGNATURE_TEXT`. A assinatura fica na activity para mudar a normalização sem quebrar
  replay. `fix_attempt` a copia para `FixAttempt.signature`, e `_fix_until_green` pergunta
  (`stagnation_question`, rótulo `STAGNATION_QUESTION`) quando as duas últimas tentativas da rodada
  (`stagnant`) têm a mesma assinatura não vazia, antes da checagem de `MAX_FIX_ATTEMPTS`. A
  implementação inicial não conta; a resposta reinicia a rodada (`round_start`).
  **Deploy PER-74 (PR 2):** `RunTestsRequest` ganha `round` (default `None`; payload antigo desserializa) e o
  workflow passa a preenchê-lo: deploy sem `implement-` ou `review-issue-*` rodando.
  **Deploy PER-49:** adiciona `stage_spend` antes de cada sessão e a pergunta de estagnação: deploy
  sem `plan-`, `implement-` ou `review-issue-*` rodando.
  **Deploy PER-47:** assinaturas e sequência das activities e dos workflows inalteradas
  (`review_pull` continua devolvendo `ReviewReport`); `ReviewFinding.evidence` tem default. Deploy
  livre, mesmo com `plan-`, `implement-` ou `review-issue-*` rodando.
  **Deploy PER-46:** `ReviewRequest.previous_sha`, `ReviewReport`/`ReviewRound.reviewed_sha`, `delta_base` e
  `security_skipped` entram com default: deploy sem `review-issue-*` rodando (workflow em voo desserializa
  `reviewed_sha = ""` e faz review completa na rodada seguinte).
  **Deploy PER-25:** não muda assinatura de activity nem sequência de workflow (`AIProvider.log_formatter` e
  `AIProvider.secret_values` são internos ao worker); pode ir a deploy com workflows rodando.
  **Deploy PER-45:** `FixRequest.attempt` entra com default (`0` grava rodada nula) e nenhuma sequência
  de workflow muda; `GitHubActivities` recebe o `token_store` só no construtor. Deploy livre, mesmo
  com `plan-`, `implement-` ou `review-issue-*` rodando.
- **Eventos da execução (PER-18):** no mesmo SQLite, `events` (`CREATE TABLE IF NOT EXISTS`, sem mexer no
  `user_version`; índices `events_issue` e `events_open`). Colunas: `key` (PK, idempotência), `issue_id`,
  `workflow_id`, `run_id`, `activity`, `level`, `kind`, `text` (até 2000), `detail` (até 8000), `reason`,
  `comment_id`, `files` (JSON, `NULL` se vazio), `sha`, `question_key`, `created_at`/`expires_at`/`closed_at`
  (ISO 8601 UTC, `workflow.now()`). Tipos e níveis: `question` (WARNING), `answer` (INFO), `failure` (ERROR),
  `stopped` (INFO), `merged` (INFO). Motivos da pergunta (`QuestionReason`, um por chamada de `_ask`):
  `decision` (análise e asks da review), `fix_limit` (`MAX_FIX_ATTEMPTS`, estagnação, `MAX_REVIEW_ROUNDS`),
  `sensitive_merge` (com `files` e `sha`), `merge_conflict`, `merge_blocked`, `blocked`, `budget`,
  `interrupted`, `split`. `text` é o rótulo curto, `detail` a pergunta inteira sem o rodapé, `comment_id` o
  id devolvido pelo `post_comment`, `expires_at` o deadline do `_ask`. **Fechamento** (`EventStore.record`,
  na mesma transação do insert): `answer` fecha a pergunta de `question_key`; `failure`, `stopped` e `merged`
  fecham toda `question` aberta do mesmo `workflow_id` (qualquer `run_id`); repetir o evento não duplica e
  reaplica o fechamento. **Quem grava:** `_ask` (pergunta e resposta), os wrappers `run` de plan, implement e
  review (`failure` só para `FailureError` que não seja cancelamento, relançando a original; `stopped`;
  `merged`) e pause/cancel (um `stopped` por workflow parado, `run_id` nulo). Falha na gravação só loga
  (`workflow.logger.warning`); cancelamento propaga. Avisos de limite de uso ficam fora (a PER-25 guarda o
  detalhe). **Deploy PER-18:** activity nova muda a sequência de `plan-`, `implement-`, `review-issue-*`,
  `pause-` e `cancel-issue-*`: deploy sem nenhum deles rodando.
- **Último webhook (PER-28):** no mesmo SQLite, `factory_state(key, value, updated_at)` (`CREATE TABLE IF
  NOT EXISTS`, sem mexer no `user_version`), chave `last_webhook_at` (ISO 8601 UTC), gravada por
  `orchestration/webhook_store.py` (`WebhookStore.touch`, UPSERT). Uma das poucas escritas da `api`: o
  handler do Linear grava a hora (`asyncio.to_thread`) depois de validar a assinatura e o
  `webhookTimestamp`, antes de decidir o tipo do evento, então o webhook ignorado também conta; assinatura
  inválida ou timestamp vencido não grava. Falha na gravação só gera warning e não muda a resposta. O store
  fica em `app.state.webhook_store` (`create_app(..., webhook_store=...)` e `create_private_app(..., webhook_store=...)`, default a partir de
  `settings.token_usage_db`; o construtor não toca no disco). `WebhookStore.last_received()` lê por
  `connect_readonly` e devolve `None` sem banco, sem tabela ou sem linha; serve ao aviso "No events from
  Linear" da Overview (PER-29).
- **Metadados de projetos e issues (PER-26):** no mesmo SQLite (`MetadataStore`, `CREATE TABLE IF NOT
  EXISTS`, sem mexer no `user_version`), duas tabelas.
  `projects`: `project_id` (PK, projeto do Linear), `name`, `prefix` (`team.key` da issue; o Linear não
  tem prefixo de projeto), `description`, `url`, `repo`, `default_branch`, `test_command` (do último
  `target` resolvido de uma issue do projeto), `trigger_labels` (JSON ordenado com
  `config.DEFAULT_TRIGGER_LABELS`, hoje `bug` e `feature`; o `.factory.toml` e o dispatch não mudam),
  `updated_at`.
  `issues`: `issue_id` (PK), `identifier`, `title`, `url`, `project_id` (`NULL` para issue sem projeto,
  com repo pelo pin), `epic_id`/`epic_identifier`/`epic_title` (o `parent` no Linear; sub-issues da PER-50
  têm a mãe como épico), `type` (primeira label da issue, na ordem do Linear, que esteja nas labels de
  gatilho, com a grafia do Linear; `NULL` se nenhuma), `priority` (0 a 4) e `priority_label`, `repo` (o
  `target.repo` da issue, que pode divergir do projeto), `branch` (`factory/<identifier>`), `blocked_by`
  (JSON de identifiers; `NULL` quando livre), `started_at`, `finished_at`, as colunas da PR (`pr_number`,
  `pr_url`, `pr_state` `open`/`merged`/`closed`, `pr_merge_sha`, `pr_merge_method` `squash`) e
  `updated_at`; índices `issues_project`, `issues_epic` e `issues_identifier`.
  **Regras:** campos de repo (`repo`, `branch`, `default_branch`, `test_command`) só são escritos com
  `target`; sem ele (fila, backfill) ficam como estão. `blocked_by=None` não mexe e tupla vazia limpa.
  `started_at` é a hora da activity no primeiro `record_issue` com `started=True` e nunca é sobrescrito;
  a fila não conta. `finished_at` é a hora em que a PR foi gravada como `merged`; cancelamento não o
  preenche. `merged` nunca volta para outro estado. `record_pull` sem linha da issue não insere nada. As
  horas vêm de `datetime.now(UTC)` dentro da activity, nunca do workflow. `GitHubClient.merge_pull`
  devolve o sha do merge (PR já mergeada usa `merge_commit_sha`) e `RepoTarget.default_branch` vem do
  `resolve_repo`; históricos antigos desserializam com `""`, tratado como desconhecido.
  **Quem grava:** as activities `record_issue` (busca a issue no Linear; 60 s, 3 tentativas; issue
  inexistente é `ApplicationError` não retentável) e `record_pull` (30 s, 3 tentativas), chamadas pelo
  helper `metadata_reporting` (falha depois das tentativas só loga; cancelamento propaga) e o `MetadataStore`.

  | Workflow | Ponto | Chamada |
  |---|---|---|
  | Plan | bloqueado, depois do `upsert_comment` | `record_issue(id, blocked_by=<identifiers>)` |
  | Plan | logo depois de `resolve_target` (antes do `_resume`) | `record_issue(id, target=target, blocked_by=(), started=True)` |
  | Implement | logo depois de `resolve_target` | `record_issue(id, target=..., started=True)` |
  | Implement | depois de `open_pull_request` | `record_pull(PullRecord(id, pr_url, PR_OPEN))` |
  | Review | logo depois de `resolve_target` | `record_issue(id, target=..., started=True)` |
  | Review | primeira PR encontrada no run (uma vez por run) | `record_pull(PullRecord(id, pull.url, PR_OPEN))` |
  | Review | `merge.merged` | `record_pull(PullRecord(id, pull.url, PR_MERGED, merge.sha, MERGE_METHOD_SQUASH))` |
  | Cancel | `rollback.closed_pull` não vazio | `record_pull(PullRecord(id, rollback.closed_pull, PR_CLOSED))` |

  **Backfill:** `software-factory-backfill` (`metadata_backfill.py`) percorre, em sequência, os `issue_id`
  de `sessions` e `events` sem linha em `issues` (`MetadataStore.unknown_issue_ids`), busca cada um no
  Linear e grava projeto e issue sem `target` e sem `started_at`. Issue não encontrada vai para
  `não encontradas`; erro numa issue é logado e vai para `falhas`, sem parar as demais. Imprime
  `gravadas: N, não encontradas: N, falhas: N` e sai com 1 se houver falha. Idempotente: issues já em
  `issues` não vão ao Linear. Exige `LINEAR_API_KEY`; usa `TOKEN_USAGE_DB`.
  Se o workflow é cancelado logo após um merge bem-sucedido, ou `record_pull(merged)` falha após os
  retries, a issue fica com `pr_state = open` e `finished_at` NULL; nada reconcilia depois (a
  gravação só loga).
  **Deploy PER-26:** activities `record_issue`/`record_pull` novas em `plan-`, `implement-`,
  `review-issue-*` e `cancel-issue-*`; deploy só sem nenhum deles rodando. Depois do deploy, rode
  `software-factory-backfill` uma vez (no compose: `docker compose run --rm -T worker
  software-factory-backfill`).
- **Estado das issues (PER-27):** cada `plan-`, `implement-` e `review-issue-*` publica o que está
  fazendo em search attributes do Temporal (`workflow.upsert_search_attributes`, síncrono, sem I/O),
  para a UI listar e derivar o estado da issue sem abrir o histórico. Texto da pergunta, prazo e
  mensagem de erro ficam nos eventos da PER-18; tokens por etapa no SQLite (PER-29); o bloqueador da
  fila em `issues.blocked_by` (PER-26).

  | Atributo | Tipo | Valor |
  |---|---|---|
  | `FactoryIssueIdentifier` | Keyword | `issue.identifier`, no início do run |
  | `FactoryStage` | Keyword | `plan`/`implement`/`review` (`STAGE_*` de `token_usage.py`), no início do run |
  | `FactoryAttempt` | Int | implement: correções desde a última resposta (0 = implementação inicial, 1..5 contra `MAX_FIX_ATTEMPTS`); review: rodada contra a trava (`fix_rounds + 1`, 1..3 contra `MAX_REVIEW_ROUNDS`); plan: não publica |
  | `FactoryActivity` | Keyword | activity de sessão em `execute_session` (`generate_plan`, `implement_plan`, `analyze_failure`, `implement_fix`, `run_tests`, `review_pull`, `implement_review_fix`, `resolve_conflicts`); `interruption_wait` durante o `_sleep_in_state` |
  | `FactoryWaiting` | Bool | `True` no `_ask` depois do `post_comment`; `False` no início, na resposta, ao sair do status e no outcome |
  | `FactoryWaitingReason` | Keyword | o `QuestionReason` do `_ask` (`decision`, `fix_limit`, `sensitive_merge`, `merge_conflict`, `merge_blocked`, `blocked`, `budget`, `interrupted`, `split`); removido quando `FactoryWaiting` volta a `False` |
  | `FactoryOutcome` | Keyword | no fim do run, ver abaixo |

  **Outcomes** (`FactoryOutcome`): `pr_opened`, `no_plan`, `skipped`, `stopped`, `merged`, `no_pr` (já
  existiam) e `planned`, `blocked`, `resumed`, `delivered`, `split`, `failed`, `paused`, `canceled`
  (novos em `models.py`). Plan: `plan_outcome(PlanResult)`, com prioridade `blocked` > `stopped` >
  `split` > `delivered` > `resumed` > `planned`. Implement e review: `result.outcome`.
  **Quem publica:** o run das três workflows fica num helper só, `SessionWorkflow._run_tracked`
  (`sessions.py`): publica identificador e etapa no início e o outcome no fim. `FailureError` que não
  é cancelamento → `failed` (e o `record_failure` de antes); `asyncio.CancelledError` ou `FailureError`
  de cancelamento → o outcome recebido pelo signal `stop_requested`, ou `canceled` sem signal
  (cancelamento pela UI do Temporal); nos dois a exceção original é relançada (o upsert feito no
  `except CancelledError` chega ao histórico). O resto: `_ask` (`FactoryWaiting`/`FactoryWaitingReason`
  ao perguntar, limpos ao receber a resposta), `execute_session` e `_sleep_in_state`
  (`FactoryActivity`), `FactoryAttempt` em `_fix_until_green` (via `_publish_fix_attempt`, que
  `ReviewIssueWorkflow` sobrescreve com um no-op para o loop de correção não trocar a rodada) e, no
  review, no início de cada rodada. No review a rodada é publicada depois do `_sync_branch`: uma
  pergunta `merge_conflict`/`resolve_conflicts` na sincronização da rodada N ainda mostra a rodada
  N-1 (ou nada na rodada 1).
  **Signal `stop_requested(outcome)`:** declarado em cada subclasse (como `human_answer`), delega a
  `SessionWorkflow._receive_stop`, que guarda o outcome. `CancelActivities.stop_issue_workflows` o
  envia antes do `cancel`: `paused` se o `workflow_id` da activity começa com `pause-issue`,
  `canceled` nos outros casos; `NOT_FOUND` no signal = fechou sozinho, pula o workflow. A assinatura
  da activity não muda.
  **Registro:** `run_worker` chama `register_search_attributes` na subida, antes de ouvir a fila: uma
  chamada `AddSearchAttributes` por atributo no namespace do client; `ALREADY_EXISTS` é ignorado, outro
  erro derruba a subida. Uma chamada por atributo porque, num lote, um atributo já existente faz o lote
  todo falhar e os novos não entrariam. Upsert de atributo não registrado faz a workflow task falhar
  para sempre (`BadSearchAttributes`), por isso `tests/temporal_env.py` também registra. Temporal Cloud
  não aceita isso pelo operator service: lá o registro é manual (README).
  `FactoryActivity` guarda a última activity de sessão (ou `interruption_wait`) e não é limpo depois;
  activities que não são de sessão (PR, merge, commit) não o atualizam, então a UI (PER-29) só deve
  exibir `activity` em execução rodando.

  **Derivação** (`issue_view.derive_issue_view`, função pura; a PER-29 só lista e chama): a execução
  mais recente (maior `started_at`) entre todas decide estado, etapa e dica. Estados `STATE_*`:
  `waiting`, `running`, `merged`, `stopped`, `failed`, `queued`, `idle` (a última execução fechou
  passando a vez: `planned`, `resumed`, `pr_opened`, `no_plan`, `skipped`, `split`, `no_pr`; a UI usa
  o `outcome`) e `legacy` (execução sem `FactoryStage` que não falhou, iniciada antes do deploy; a UI mostra o
  `temporal_status`; sem `FactoryStage` com status `failed`/`timed_out` é `failed`). A ordem da tabela é a ordem de avaliação.

  | Última execução | Estado | Dica (`action`, `move_to`) |
  |---|---|---|
  | sem `FactoryStage`, status `failed`/`timed_out` | `failed` | `retry`, sem `move_to` (etapa não gravada) |
  | sem `FactoryStage` (outro status) | `legacy` | `none` |
  | rodando, `waiting` | `waiting` | `answer` |
  | rodando | `running` | `auto` |
  | outcome `merged` ou `delivered` | `merged` (etapa `done`) | `none` |
  | outcome `blocked` | `queued` | `auto` |
  | outcome `failed`, ou status `failed`/`timed_out` | `failed` | `retry`, gatilho da etapa |
  | outcome `paused` | `stopped` | `resume`, `To Do` |
  | outcome `canceled`, ou status `canceled` | `stopped` | `restart`, `To Do` (branch e PR desfeitas: replaneja) |
  | outcome `stopped`, ou status `terminated` | `stopped` | `resume`, gatilho da etapa |
  | outro outcome | `idle` | `none` |

  **Dica de retomada** (`issue_view.retry_hint(view)`, PER-71): texto pronto só em `failed`, `None`
  nos outros estados. `plan` → `Move the issue back to To Do to retry.`, `implement` → `Move the issue
  back to In Progress to retry.`, `review` → `Move the issue back to In Review to retry.`; execução sem
  `FactoryStage` (falhou antes do `publish_start`) ou etapa fora do mapa → `Check the run in Temporal
  before retrying.`

  Gatilho da etapa (`TRIGGER_STATES`): `plan` → `To Do`, `implement` → `In Progress`, `review` → `In
  Review`. **Stepper** (`IssueView.steps`, sempre 4: `plan`, `implement`, `review`, `done`): cada
  etapa usa a sua execução mais recente. Rodando → `waiting` ou `running`; fechada com
  `failed`/status `failed`/`timed_out` → `failed`; `paused`/`canceled`/`stopped`/status
  `canceled`/`terminated` → `stopped`; `blocked` → `not_started`; outra fechada → `done`. Sem
  execução: `done` se alguma etapa posterior tem execução (retenção de 30 dias, ou issue movida à
  mão), senão `not_started`. `done` é `done` só com estado `merged`. `duration` = `closed_at −
  started_at` (ou `now − started_at` rodando); `None` sem execução. `started_at`/`finished_at`
  (PER-74) são o início e o fim da execução mais recente da etapa (`finished_at = None` enquanto
  roda; os dois `None` sem execução). `attempt` vem da execução;
  `attempt_limit` = `MAX_FIX_ATTEMPTS` no implement e `MAX_REVIEW_ROUNDS` no review, `None` nas outras.
  **Deploy PER-27:** upserts novos em `plan-`, `implement-` e `review-issue-*` (comandos novos na
  sequência) e signal novo enviado por `pause-`/`cancel-issue-*`: deploy sem nenhum deles rodando.
  Workflows de antes do deploy aparecem como `legacy`, exceto os que falharam ou expiraram
  (`failed`/`timed_out`), que aparecem como `failed` com a dica de etapa desconhecida (PER-71).
- **API de leitura da UI (PER-29, parte 1):** pacote `ui/`, montado em `create_private_app` com
  `FACTORY_API_TOKEN` (Bearer ou cookie `factory_session`, pelo `http_auth.auth_dependency`; sem token
  o app privado não sobe e as rotas não existem). Só `GET`, sem efeito colateral: o SQLite é lido por `connect_readonly` (os
  stores de escrita criam tabela no construtor e não são usados), e banco, tabela ou coluna ausente
  (banco antigo) viram "sem dados" (listas vazias e zeros; detalhe e sessão respondem 404).
  - **Rotas:** `/api/header` (janela de 5h do Claude: `utilization`, `resets_at`, `alert` ≥ 0,8),
    `/api/health` (Temporal `ok`/`unreachable` por `count_workflows` com 3 s, último webhook e se foi
    nas últimas 24 h, `workspace.new` = sem projetos e sem sessões), `/api/overview`,
    `/api/executions` (`state` repetível, `type`, `period=today|week|14d|range` com `from`/`to`,
    `page`, `page_size` ≤ 100; parâmetro inválido → 422), `/api/executions/{identifier ou issue_id}`,
    `/api/search?q=`, `/api/sessions/{key}`, `/api/sessions/{key}/log?cursor=` e
    `/api/sessions/{key}/log/download`. `/api/sessions/{key}` e os nós de sessão de IA da árvore do
    detalhe trazem `auth_kind` (`subscription`, `api_key` ou `null` = sessão anterior à PER-72, ainda
    rodando ou banco sem a coluna); o card "5-hour window" (PER-60) escolhe por ele entre a janela da
    assinatura e o custo da sessão.
  - **Abordagem B (lista em memória):** o estado só existe no Temporal, então a lista lê tudo do
    período e filtra, ordena e pagina em Python (paginação e total certos, nenhum workflow muda; com
    ~5 projetos são centenas de issues). Duas consultas ao visibility: (1) quem entra:
    `WorkflowType IN (Plan/Implement/ReviewIssueWorkflow) AND (StartTime >= início OR CloseTime >=
    início OR ExecutionStatus = 'Running' OR FactoryOutcome = 'blocked')` (o `blocked` traz as issues
    na fila, cujo run pode ser antigo); (2) o histórico completo dessas issues (e das que o SQLite põe
    no período), por `WorkflowId IN (...)` em lotes de 50 issues, para o estado e o stepper verem
    todas as execuções. Teto de 5000 execuções (`truncated: true`) e prazo de 10 s por consulta. O
    estado sai de `derive_issue_view`; issue só no SQLite (fora da retenção) tem `state: null`.
  - **Regras:** última atualização = o maior entre início/fechamento dos runs, `sessions.recorded_at`,
    `session_logs`/`test_runs` e `issues.updated_at` (e a pergunta aberta); a issue entra no período
    por ela. Overview: semana corrente `[now−7d, now)` contra a anterior `[now−14d, now−7d)` para
    issues ativas (algum run aberto na janela), merges (`issue_merges`, senão `issues.finished_at` com
    PR `merged`) e custo; `active` = estados `running`, `waiting` e `queued`. Detalhe (PER-74, PR 2): a
    árvore (`runs`) é uma lista de etapas; cada etapa traz `attempts`, uma por tentativa de correção
    (`round` gravado nas sessões e em `test_runs.round`; `null` vira `0` = tentativa inicial). Teste
    sem `round` (linha antiga) herda o round do nó de IA mais recente do mesmo run que começou antes
    dele. Status da tentativa: `running` se algum nó roda, senão o do último teste, senão o do último
    nó; duração = soma, por segmento `(workflow_id, run_id)`, de primeiro início a maior fim dos nós do
    run (rodando = `now`), porque um retry abre outro run do `implement-issue-*` cujos rounds recomeçam e
    o intervalo ocioso entre os runs não conta; a da etapa soma os runs do workflow (sem run no
    visibility, soma as tentativas). O `round` da árvore é absoluto (`len(attempts)+1` /
    `len(rounds)+1`) e não zera depois de resposta de travamento/estagnação, enquanto o `attempt` do
    topo da linha é o contador relativo publicado; por isso `round` pode passar de `attempt_limit`.
    Na review, sessões `resolve_conflicts` (round `null`) caem na tentativa 0. Tokens/custo da tentativa e da etapa somam só os nós de
    IA (`run_tests` fica fora). Limitação conhecida: dentro da review, o loop de testes vermelhos
    (`analyze_failure`/`implement_fix`) grava a numeração da correção, que pode coincidir com a da
    rodada e cai na tentativa de mesmo número. Sessão sem run no visibility não some: entra na
    tentativa pelo `round`. `fix_attempts` conta `implement_fix`/`implement_review_fix` pela
    activity. Campos novos (aditivos): `GET /api/sessions/{key}` traz `failover_from` (provedor que
    atingiu o limite antes), `window` (`{provider, share, resets_at}`: soma das fatias de janela de 5h
    da sessão e o maior `resets_at`; `null` sem amostra, p.ex. chave de API) e `window_text` (texto
    pronto, `Used 3.2% of Claude's 5-hour window`; `<0.1` para fatia positiva abaixo de 0,05%);
    sessão de teste traz `command`; `header.links.branch` = `https://github.com/{repo}/tree/{branch}`
    (`null` sem repo ou branch); todo bloco de tokens traz `in` = input + cache_write + cache_read; a
    linha de Executions traz `attempt`/`attempt_limit` no topo (`attempt` só se a etapa atual tem
    limite, `implement` ou `review`, e `attempt >= 1`; senão ambos `null`). Banco sem
    `test_runs.round`, `sessions.failover_from` ou `session_windows.provider` responde 200 com `null`s.
    Sessão `running` com o log sem escrita há mais de 10 min (ou sem arquivo) aparece como
    `stale` (o banco não muda). `run_tests` fica fora de custo e tokens (só aparece na árvore e como
    "último teste"). Tokens sempre em quatro partes + `total` e `cost_usd` (`null` sem custo
    conhecido; a soma usa só os conhecidos).
  - **Dica de retomada (PER-71):** `status_block.retry_hint` na linha expandida e no `header` do
    detalhe; texto pronto (`issue_view.retry_hint`), nunca `null` com `state: failed`, `null` nos
    outros estados; sem estado (`status_block: null`) não há dica.
  - **Bloco de estado e merge sensível (PER-74, PR 1):** só leitura, sem migration e **sem deploy
    coordenado** (nenhum workflow, activity ou `models.py` mudou); o contrato só ganha campos.
    `question` (linha expandida e `header`) e cada item de `needs_you` saem do mesmo
    `assemble.question_json`: `sha`/`sha_short` (7 caracteres; `null` sem sha), `files`,
    `merge_approval` (`reason == sensitive_merge`), `reason_text`, `expires_soon` (`expires_at − now`
    < 24 h, inclusive já expirada; sem `expires_at` → `false`) e `answerable` (`true` só se o run da
    pergunta, `workflow_id` + `run_id`, está `running` nos runs lidos, a mesma regra de
    `actions_api._waiting_question`; pergunta órfã de run fechado ou Temporal fora → `false`).
    `needs_you` também traz `created_at` (igual a `waiting_since`). `status_block` ganha
    `activity_text` (só em `running`: `"Claude is implementing the plan (implement_plan)."`, com o
    provedor da sessão `running` mais recente em `session_logs`, `reads.running_providers`; sem ele,
    `"The factory"`; `run_tests` e `interruption_wait` sem sujeito), `outcome_text` (frase principal
    de Merged com método de `issues.pr_merge_method`, branch padrão e número do PR; Stopped; Queued
    com `"Waiting for X to be done."`), `resume_hint` (Stopped pela `hint`; Queued: `"Planning
    starts automatically when it is."`) e `blocked_by` (de `issues.blocked_by`, só em `queued`, senão
    `[]`). Cada item de `steps[]` ganha `started_at`/`finished_at`. Os textos (em inglês) e a tabela
    de `reason_text` por motivo moram em `ui/state_texts.py`; `fix_limit` no implement não tem
    número porque também cobre a estagnação. Coluna ausente (banco antigo) ou `blocked_by` com JSON
    inválido viram `[]`/`null`, nunca 500.
  - **Temporal fora:** no meio da requisição, as rotas respondem 200 com o que o SQLite tem,
    `state: null` e `temporal_available: false` (o aviso é da `/api/health`). Na subida nada muda: o
    lifespan continua exigindo o Temporal.
  - **Log:** só o legível (`log_path`) sai, por cursor em bytes (`read_log` com `limit` de 2000
    linhas); o bruto (`raw_path`) nunca. Caminho fora do `FACTORY_LOG_DIR` → 404; arquivo apagado →
    `lines: []`, `done: true`. Sessão encerrada ou `stale` cujo `.jsonl` nunca virou `.gz` também
    termina (`done: true` quando a página não veio cheia), senão o front faria polling para sempre. `.gz`
    truncado ou corrompido dá `lines: []`, `done: true` (e o download manda o que deu para ler). O download é `application/x-ndjson` (descomprimido se `.gz`) com
    Bearer ou cookie de sessão (PER-30); o front baixa com `fetch` + blob (nada de
    token na query string). Links do Temporal UI usam `TEMPORAL_UI_URL` e o namespace do client.
  - **Sem deploy coordenado:** nenhum workflow ou activity mudou.
- **API de leitura da UI (PER-29, parte 2): Projects:** `ui/projects_api.py`, montado em `create_private_app`
  logo depois do router da parte 1 (mesma autenticação, mesmo `UiBackend`, mesmo `collect`). Só `GET`.
  - **Rotas:** `/api/projects?q=&state=&type=&period=&from=&to=` (cards; `q` é trecho do nome sem
    diferenciar maiúsculas, `state` repetível, parâmetro inválido → 422) e
    `/api/projects/{project_id}?period=&from=&to=` (detalhe; projeto fora da tabela `projects` → 404).
    A lista é a tabela `projects`; a issue entra no projeto por `issues.project_id`. Banco ausente:
    lista vazia e detalhe 404.
  - **Período:** o mesmo `parse_period` de Executions (default `week`). O anterior tem o mesmo tamanho
    e termina onde o atual começa. Issue no período = a última atualização cai nele.
  - **Cards:** `tokens` = sessões com `recorded_at` no período; `cost_series` = 7 dias UTC de hoje−6
    a hoje (dia sem sessão `0.0`, dia só com sessão sem custo `null`); `executions` (`total` no período,
    `completed` = mergeadas pelo SQLite); `failures` (estado `failed` no período contra o anterior,
    `trend` `up`/`down`/`flat`). Contagens "de agora", sem o filtro de período: `running` (`running` ou
    `waiting`), `queued`, `needs_you` (pergunta aberta) e `last_activity`. `type` restringe todas as
    contas; `state` filtra projetos (fica quem tem agora alguma issue no estado). Ordem: tokens do
    período, depois o nome. Sem Temporal, `failures`, `running` e `queued` são `null`.
  - **Desempenho do detalhe** (`current`/`previous`), sobre as issues mergeadas no período pela data do
    merge (`issue_merges`, senão `issues.finished_at` com PR `merged`): `merged`;
    `cycle_time_median_s` = mediana de merge − início (`issues.started_at` ou, sem ele, o primeiro run
    do visibility; sem nenhum, a issue fica fora); `first_pass_green` = fração das mergeadas cujo
    primeiro `test_runs` passou (sem teste fica fora do denominador); `human_interventions` = eventos
    `answer` das issues do projeto no período (não só das mergeadas); `cost_per_merged_usd` = custo de
    vida inteira das mergeadas ÷ quantas têm custo. "Where time and money go": por etapa, mediana da
    soma das durações dos runs, mediana do custo e fatia do custo, nas mergeadas do período atual.
    Projeto sem nenhuma issue: `empty: true`, só o cabeçalho, e o Linear não é chamado.
  - **Up next:** a única leitura que vai ao Linear na hora (`LINEAR_API_KEY` na `api`, opcional; sem
    ela `reason: "not_configured"`). Issues do projeto no To Do (páginas de 50, no máximo 4; ver PER-74
    PR 3 abaixo), só as com label
    de gatilho (o `type` vem dela); ordem prioridade 1→4 com 0 por último, depois a mais antiga no To
    Do (`history`; sem entrada, `createdAt`); 5 itens, com bloqueios (`unfinished_blockers`). Cache em
    memória por projeto e por processo: sucesso 60 s, falha 15 s, prazo de 5 s por chamada, um
    `asyncio.Lock` por projeto (requisições simultâneas esperam a mesma chamada). Linear fora, 429 ou
    erro GraphQL: 200 com `available: false`, `reason: "unavailable"`. Nada é gravado.
  - **Sem deploy coordenado:** nenhum workflow ou activity mudou.
- **API de leitura da UI (PER-29, parte 3: Usage):** `ui/usage_http.py`, router próprio montado em
  `create_private_app` logo depois do da parte 2, com o mesmo `UiBackend` e a mesma autenticação. Só lê o SQLite
  (`reads.readonly`, uma conexão por requisição) e não fala com o Temporal.
  - **Rotas:** `/api/usage` (`period`, `cards` com `cost`, `cost_per_merged_issue`, `cost_per_issue`
    e a `window` de 5h do Claude igual à do `/api/header`; `by_project` com as etapas e o `share`;
    `by_kind` por etapa; `token_mix`; `options` dos filtros; `summary` e `notes` por regra) e
    `/api/usage/issues` (tabela "Issues por custo", `page`/`page_size` ≤ 100, com `median_usd`; cada
    item com `drivers`). Filtros comuns: `project` (id), `type` e
    `epic` (sem diferenciar maiúsculas) e `period=today|week|14d|30d|range` com `from`/`to`. Default
    `30d` (`now − 30d`, tratado em `usage.resolve_period`, sem mexer no `parse_period`). Parâmetro
    inválido → 422.
  - **Universo:** sessões de `sessions` com `recorded_at` em `[início, fim)` (data vazia ou inválida
    fica de fora), cortadas pela issue (`issues`). Issue sem linha em `issues` (sem backfill) entra
    sem filtro, como projeto `null`, e sai com qualquer filtro. As `options` saem das sessões do
    período sem os filtros.
  - **Custo:** os cards, os cortes e a tabela usam o custo **no período** (a soma da tabela bate com o
    card). O `cost_per_merged_issue` usa o custo **total** das issues mergeadas no período (merge por
    `issue_merges`, senão `issues.finished_at` com PR `merged`), em qualquer data: soma dos custos
    conhecidos ÷ mergeadas. Custo sempre só dos conhecidos; nenhum conhecido → `null` (sessões Codex
    sem custo contam em tokens e sessões, e issue só com elas fica fora da mediana e da média).
  - **Tipo e rodadas:** tipo = `session_kind` → `activity` (sessões de antes da PER-45) → `unknown`.
    Rodadas = linhas de `review_rounds` no período; banco sem a tabela → maior `round` das sessões de
    review da issue no período (0 sem nenhum). Correções = `implement_fix`/`implement_review_fix`;
    perguntas = `events` `question` criados no período, abertos ou fechados.
  - **Textos por regra (PER-70):** `ui/usage_texts.py`, regras determinísticas sobre as sessões
    **filtradas** (as mesmas dos cards), sem IA, em inglês. `drivers` de cada item da página (no
    máximo 2, em ordem de prioridade): correções `implement_fix`; rodadas de review (limite de
    `MAX_REVIEW_ROUNDS` ou ≥ 2); `implement_review_fix`; pergunta `sensitive_merge`; conflito
    (sessão `resolve_conflicts`, senão pergunta `merge_conflict`); pergunta `fix_limit`
    (`MAX_FIX_ATTEMPTS`); demais perguntas (inclusive `reason` nulo); sem nenhuma dessas, "Straight
    path" primeiro; depois etapa com ≥ 60% do custo da issue (≥ 2 etapas com custo conhecido) e pouco reuso de cache
    (< 50% da entrada vindo de `cache_read`). Tipos de sessão por `activity` ou `session_kind`; o
    `reason` vem de `usage_reads.question_reasons_between`. `summary`: etapa mais cara e o fix loop
    (`analyze_failure` + `implement_fix`), projeto mais caro (com ≥ 2 projetos conhecidos) e issue
    com custo ≥ 2× a mediana; `null` sem custo conhecido. `notes.by_kind`: custo do fix loop contra
    o da primeira implementação (`implement_plan`; "nearly as much" a partir de 75%);
    `notes.token_mix`: aviso quando `cache_read` ≥ 50% dos tokens. Sem dados → `summary: null` e
    notas `null`.
  - **Sem deploy coordenado:** nenhum workflow, activity ou schema mudou (nem na PER-70).
- **Projects, Usage e filtros (PER-74, PR 3):** só leitura e montagem, sem migration, sem env nova
  e **sem deploy coordenado** (nenhum workflow, activity ou `models.py` mudou). O contrato só ganha
  campos, com uma exceção: `by_kind[].kinds[]` da Usage passou a vir agrupado.
  - **`/api/header`:** sempre `window` (ou `null`), `needs_you_count` (perguntas abertas, o mesmo
    conjunto do `needs_you` do `/api/overview`; banco sem `events` → 0) e `linear_url`. O
    `linear_url` sai do banco: prefixo `https://linear.app/<workspace>` da `issues.url` mais recente
    (por `updated_at`); sem issue que case, da `projects.url`; url nula ou de outro host é ignorada;
    sem nada, `null`.
  - **`/api/executions`:** `options.types` = tipos distintos das issues atualizadas no período, sem
    os filtros de `state`/`type` (sem diferenciar maiúsculas; fica a grafia que ordena primeiro).
    `sort=updated` (padrão, mais recente primeiro) ou `sort=cost` (custo total desc, custo `null` no
    fim, empate pelo mais recente); outro valor → 422.
  - **`/api/projects`:** `options.types` como em Executions, só com issues de projetos conhecidos.
    Cada card ganha `description` e `cost_7d_usd` (soma das sessões nos 7 dias da `cost_series`:
    sem sessão `0.0`, só sessões sem custo `null`).
  - **`/api/projects/{id}`:** `header.running` (issues em `running`/`waiting`, como no card; `null`
    com o Temporal fora) e `header.repo_url` (`https://github.com/<repo>` ou `null`), inclusive no
    estado vazio; cada item de `recent` ganha `stages` (o mesmo da linha expandida,
    `assemble.stages_json`). `up_next.total` = issues no To Do com label de gatilho: a consulta
    pagina com `after`/`pageInfo` (50 por página, teto `UP_NEXT_MAX_PAGES = 4`, todas dentro do
    mesmo prazo de 5 s); sem `pageInfo` vale uma página; passando do teto, o total é parcial e sai
    um warning. `null` quando `available` é `false`.
  - **Usage:** `by_project[].issues` (issues distintas com sessão no período, depois dos filtros);
    `by_kind[].kinds[]` = `{kind, label, sessions, cost, members}`, com os kinds legados normalizados
    (`implement_plan→implement`, `analyze_failure→analyze`, `implement_fix→fix`,
    `implement_review_fix→review_fix`) e as lentes `lens_*` num grupo `lens` cujos `members` listam
    cada lente (rótulos em `usage.KIND_LABELS`; desconhecido → nome legível); `cards.window.alert_at`
    = 0,8; `issue_rows[].outlier` = custo ≥ 2× a mediana (`usage.OUTLIER_MULTIPLE`, o mesmo limiar
    do `summary`), `false` sem custo ou sem mediana.
  - **Fora, por decisão:** a comparação com o período anterior nos cards da Usage não entra (saiu do
    mock).
- **Ações pela UI (PER-53):** `linear/actions.py` e `ui/actions_api.py`, montado só em `create_private_app`
  (com `LinearClient` da `LINEAR_API_KEY`; sem a chave, 503). As rotas escrevem no Linear e nunca sinalizam o
  Temporal: o reply volta ao workflow pelo webhook, como se fosse digitado no Linear.
  - **`/answer` e `/approve-merge`:** respondem no thread da pergunta aberta mais recente da issue cujo
    workflow tem run `running` (pergunta de workflow que morreu → 409). O comentário tem id determinístico
    (`action_comment_id`), então repetir a chamada, ou dois cliques simultâneos, não duplica
    (`already_posted`). Texto de `/answer` + rodapé da UI; pergunta `sensitive_merge` só aceita `/approve-merge`.
  - **Decisão 1 (merge sensível):** qualquer reply ao thread confirma o sha perguntado; por isso
    `/approve-merge` exige o sha completo (sem diferenciar maiúsculas) igual ao do evento aberto e responde
    "Confirmo o merge do sha `<sha>`.". Sem mudança de workflow, sem restrição de deploy.
  - **Decisão 5 (`/stop`):** mover a issue para `Paused` (`STATE_PAUSED`), nunca para o status de cancelamento.
    Caminho: `stop` → Linear `Paused` → webhook `should_pause` → `PauseIssueWorkflow`, que para as etapas e
    comenta (a rota não comenta). Ordem: `Paused` já é o status atual → `already_paused`; status `Paused`
    ausente no time → 409 (antes do Temporal); sem run `running` → 409; senão move. Branch e PR ficam;
    retomar = voltar a issue para `To Do`. Sem mudança de workflow, sem restrição de deploy.
  - **Falhas:** recusa de negócio → 409; Linear fora ou chave inválida → 502 sem a chave; Temporal fora → 503.
- **Perguntas humanas:** se a análise gera `question.md`, ou após `MAX_FIX_ATTEMPTS = 5` correções
  seguidas sem verde (o próprio workflow pergunta; a resposta zera o contador), o workflow posta
  um comentário no Linear (`post_comment`, id gerado com `workflow.uuid4()`; vale o id devolvido) e
  espera o signal `human_answer`. A pergunta de travamento entra nas clarificações só como rótulo curto. A resposta é um **reply na thread** da pergunta (`parentId` == id do comentário).
  Sem resposta em `HUMAN_ANSWER_TIMEOUT = 7 dias` o workflow falha.
- **Parar o loop:** mover a issue para fora de `In Progress`. O status é checado antes de cada
  tentativa e, na espera, a cada `ANSWER_POLL_INTERVAL = 1h` (retry ilimitado,
  `STATUS_CHECK_RETRY`); resultado `OUTCOME_STOPPED`, sem PR. Falha inesperada: sem compensação,
  issue fica em `In Progress`.
- **Review (`ReviewIssueWorkflow`, `In Review`):** exige PR aberta de `factory/<ID>` e o status `Done`
  no time (validado no início). Cada rodada, em um sandbox, roda primeiro o `test_command` (`run_tests`,
  12 min, sem retry) no head clonado: vermelho mata o sandbox, entra no `_fix_until_green`, conta
  rodada e volta à review (nada vermelho é revisado nem mergeado). Verde: roda em paralelo as lentes `correctness`
  (`requesting-code-review`) e `security` (dois `claude -p` só leitura). **Escopo (PER-46):** a rodada 1
  revisa o diff inteiro da PR (merge-base → head). A rodada seguinte (`ReviewRequest.previous_sha`, o
  `reviewed_sha` da rodada mais recente que revisou de fato) revisa só o delta,
  `git log -p --cc --first-parent --no-renames <anterior>..HEAD` (só os commits da branch: do merge da
  default feito por `_sync_branch` entra só a resolução de conflito, escrita pela `_conflict_session`, e o
  código da default fica fora; `--no-renames` faz o rename puro aparecer como arquivo novo + removido, com
  cabeçalhos, para não esconder um `git mv` para arquivo de risco), e leva no prompt os achados em aberto
  (`fix`/`ask` da rodada anterior) como a pergunta "as correções resolvem estes achados?". Se `<anterior>` não for ancestral de `HEAD`
  (`git merge-base --is-ancestor`; force-push ou sha fora do clone raso), cai para a review completa
  (`delta_base = ""`). O sha anterior é validado com `SHA_RE`. Cada lente confirma os
  achados no código e grava um relatório JSON (`CORRECTNESS_PATH`/`SECURITY_PATH`) com evidência;
  JSON inválido falha sem retry. A triagem decide em código (`mechanical_decision`): `minor` vira
  `note` e achado com a mesma chave que foi `fix` (ou `issue`, salvo security critical) em rodada
  anterior herda a decisão. **Régua da rodada seguinte** (só `important`): chave nova vira `issue`
  ("important novo na rodada seguinte: vira follow-up"); chave que foi `reject` vai à triagem sem `fix`
  permitido; chave que foi `ask` vai à triagem com `fix` permitido; `fix` e `issue` anteriores se mantêm.
  **Security condicional:** a lente de correctness sempre roda; a de security roda na review completa, com
  achado de security em aberto, ou se o patch do delta casar `RISK_PATTERNS` (linhas de conteúdo dos hunks,
  inclusive as do formato combinado `@@@` do `--cc`), tiver arquivo binário ou tocar
  `RISK_FILES` (os de `SENSITIVE_PATTERNS` mais `.env`, `Dockerfile`, compose, lockfiles e manifestos); senão
  é pulada e o resumo da rodada diz (`Lente de security pulada: o delta não toca superfície de risco.`).
  Com delta, o resumo traz `Escopo: só o delta desde \`<12 chars>\`.`. Só se sobrar achado ambíguo roda a sessão de triagem **sem ferramentas**
  (`TRIAGE_ACCESS = no_tools`, 5 min), que recebe no prompt os relatórios e decide por achado: `fix`
  (bloqueia o merge), `issue` (follow-up no Linear), `reject` (falso positivo, com razão) ou `ask`
  (decisão grande, vira pergunta); sem achado ambíguo não há sessão de triagem. Ids dos achados:
  1..N na ordem correctness, security. Achado `minor` nunca vira `fix` (o loop converge). Follow-ups são criados **sem**
  label de gatilho (não encadeiam planejamento → implementação → review) e deduplicados entre
  rodadas. Cada rodada posta um comentário de resumo no Linear. Com `fix`, uma sessão de correção
  (+ `run_tests`, commit e push) e nova rodada. Sem `fix`: merge squash da PR **sem humano** com
  `sha` = commit revisado; se o head mudou desde a review (`head_changed`), revisa de novo sem
  perguntar, e isso conta rodada. **Arquivos sensíveis:** `review_pull` calcula, antes de qualquer
  Claude, `git diff --name-only --no-renames <base_sha> HEAD` (renomeação lista os dois lados) filtrado por `SENSITIVE_PATTERNS`
  (sempre sobre o diff inteiro da PR, em toda rodada; `review_scope.py`: `CLAUDE.md` e `AGENTS.md` (em qualquer diretório), qualquer coisa sob `.claude/`, `.github/workflows/`, `pytest.ini`, `tox.ini`, `setup.cfg`, `pyproject.toml`, `conftest.py`, `.pre-commit-config.yaml`, `Makefile` e `.factory.toml`) em `ReviewReport.sensitive_files`; se não estiver vazio, a review
  aprovada pergunta no Linear antes do merge e a resposta confirma o merge daquele sha (não pergunta
  de novo pelo mesmo sha). A pergunta só acontece com `RepoTarget.confirm_sensitive_files` verdadeiro:
  vem de `FACTORY_CONFIRM_SENSITIVE_FILES` do worker (`FactorySettings.confirm_sensitive_files`,
  default `true`, valor inválido falha na inicialização), gravado por `resolve_repo` no `RepoTarget`
  (fica no histórico de cada execução; nunca lido do `.factory.toml` nem de arquivo do repo alvo).
  Com `false`, a review aprovada e verde faz o merge direto; o resumo da rodada sempre lista os
  arquivos sensíveis (com a nota "merge sem confirmação" quando desligado). Título, detalhe, motivo e resumo vindos do LLM vão cercados (`_fence`) nos
  prompts. Follow-ups: chave `lens + file + title` (sem a linha), título limitado a 200 caracteres. PR que não pode ser mergeada
  (conflito, branch protection) vira pergunta no Linear com o motivo, e a resposta reinicia a review.
  Depois de `MAX_REVIEW_ROUNDS = 3` rodadas seguidas sem merge (correção, sessão de review que
  falha, testes vermelhos antes da review e `head_changed` contam; o limite de uso da conta não conta)
  o workflow pergunta como seguir; a resposta zera o contador. Parar: mover a issue para fora de
  `In Review` (checado antes de cada rodada e na espera; `OUTCOME_STOPPED`, sem merge). Merge feito:
  issue vai para `Done`. A branch `factory/<ID>` não é apagada.
- **Pin do repo:** depois do commit do plano e do kill do sandbox, `attach_link` (`linear_activities.py`,
  idempotente pela URL) grava na issue o anexo `factory/<ID>` (URL `pin_url`, subtítulo = repo). O pin
  vence o link do projeto do Linear nas etapas seguintes. Falha do anexo só loga (`workflow.logger.warning`).
  Para trocar o repo de uma issue já planejada, apague o anexo `factory/<ID>`.
- Status no Linear: o workflow começa movendo a issue `To Do → In Planning` (só se estiver em
  `To Do`; senão planeja sem mover) e, depois do commit do plano e do kill do sandbox, move para
  `In Progress`. Status procurados por nome (case-insensitive) no time da issue; status inexistente
  falha sem retry. Em falha não há compensação: a issue fica em `In Planning`.
- **Relatório de tokens:** toda sessão do Claude (menos `run_tests`) grava um `SessionRecord` no SQLite
  (`SandboxActivities` recebe o `token_store`): input, output, cache write, cache read, custo estimado,
  modelo e as amostras da janela `five_hour`. A etapa é o prefixo do id do workflow: `plan-issue-` →
  `Planejamento` (`generate_plan`); `implement-issue-` → `Implementação` (`implement_plan`,
  `analyze_failure`, `implement_fix`); `review-issue-` → `Review` (lentes, triagem, `implement_review_fix` e
  o loop analisar/corrigir quando roda dentro da review). `run_tests` não é contado. Um comentário por
  issue no Linear (`upsert_comment`) é criado ou editado com os totais por etapa, publicado
  (`publish_token_usage`) depois do commit do plano (antes de `In Progress`), depois de abrir a PR
  (antes de `In Review`), ao parar a implementação, no merge (depois de `Done`, com `final=True`, que
  acrescenta a linha `Total:`) e ao parar a review. A linha `Total:` só aparece no merge → `Done` feito pela fábrica; issue movida para
  `Done` à mão sai da review pelo caminho de parada, sem o `Total:`. Workflow que falha não publica, mas os registros
  ficam no banco e entram na próxima publicação; falha na publicação só loga warning. Id do comentário:
  UUID v4-format derivado de `sha256("token-usage:" + issue_id)`, então os três workflows acham o mesmo
  comentário. **% da janela:** a parcela da sessão é, por `resetsAt` da `five_hour`, `max(last) -
  min(first)`; só existe com `CLAUDE_CODE_OAUTH_TOKEN`, inclui outro uso da mesma conta no intervalo e
  tem granularidade de 1%. Spike (2026-11-18): o Claude emite um `rate_limit_event` após cada resposta
  da API, com granularidade de 0,01; sem evento `result`, o fallback soma o `usage` dos eventos
  `assistant` deduplicados por `message.id` (subconta output) e o registro vira parcial (`(parcial)`).
- **Tipo e rodada da sessão (PER-45):** `_run_session` grava `session_kind = access.kind.value` e a
  `round` que cada activity passa: lentes e triagem usam `len(request.history) + 1` (o mesmo número da
  rodada no workflow, inclusive com rodadas falhas); `implement_review_fix` usa `ReviewFixRequest.round`;
  `analyze_failure` usa o número da tentativa que prepara (`attempts[-1].number + 1`, ou `1`; o
  workflow manda só as últimas tentativas, então o tamanho da tupla não serve); `implement_fix` usa
  `FixRequest.attempt` (preenchido por `_session_and_tests`; `0` vira `NULL`); `plan`, `implement` e
  `resolve_conflicts` ficam com `NULL`. No fim de `review_pull` (relatório devolvido) a activity grava em
  `review_rounds` as contagens `fix`/`ask`/`issue`/`note`/`reject` da rodada, chave `(workflow_id,
  run_id, round)` com `INSERT OR REPLACE` (review repetida fica com a última). `merge_pull_request`
  grava `issue_merges` (chave `issue_id`, `INSERT OR IGNORE`) quando devolve `merged=True`, inclusive
  com a PR já mergeada (retry); o `issue_id` sai de `stage_for_workflow`. As duas gravações nunca
  derrubam a activity (falha vira warning). `kpis.py` lê as três tabelas sem abrir o `TokenStore` (não
  cria nem migra schema; banco v3 ainda não migrado conta como sem reviews, sem merges e com tipo
  desconhecido). Aprovada na 1ª rodada = a
  linha de rodada 1 mais antiga (`recorded_at`) tem `fix = 0` e `ask = 0`; issue com review mas sem
  rodada 1 → não; sem review → fora da taxa.
- **Reconciliação no startup:** o `lifespan` do servidor de webhooks (`start_reconcile` em `api.py`)
  inicia o `ReconcileIssuesWorkflow` (id `reconcile-issues`; já rodando ou erro → só log, o servidor
  sobe). No worker, `list_pending_issues` busca (GraphQL, paginado) issues com label de gatilho em
  `To Do` (→ plan), `In Progress` (→ implement) e `In Review` (→ review), e calcula o gatilho:
  `To Do` = o mais recente entre `createdAt`, a adição de label de gatilho, a entrada em `To Do` no `history` e o `completedAt` dos bloqueadores (dependência); os outros
  = a última entrada no status (sem entrada, `createdAt`). `start_missed_workflow` conta
  (`count_workflows`) runs de `<prefixo>-<id>` com `StartTime >= gatilho - CLOCK_SKEW_TOLERANCE
  (2 min)`: algum → pula (falha depois do gatilho conta como consumido); nenhum → inicia pelo
  `dispatch.start_issue_workflow` (rodando → pula). `In Planning` e label adicionada fora de
  `To Do` não são recuperados. Gatilho mais antigo que a retenção do namespace
  (`describe_namespace`; 24h no dev server) é pulado com warning, porque o run pode ter saído da
  visibility. Dev server em memória reiniciado → runs falhos voltam a rodar. A varredura cobre todos
  os times que a `LINEAR_API_KEY` enxerga.


## Dois apps, uma autenticação (PER-30)

O processo `software-factory` (`__main__.py`) conecta o Temporal uma vez e sobe dois servidores uvicorn
no mesmo loop (`run_servers`), com o mesmo cliente em `app.state.temporal`:

- **Público** (`api.create_app`, `HOST:PORT`, default `0.0.0.0:8000`): só `/webhooks/linear` e `/health`.
  É o único que o túnel ngrok encaminha; `/api/*` dá 404 aqui. O `lifespan` dele dispara a reconciliação.
- **Privado** (`api.create_private_app`, `UI_HOST:UI_PORT`, default `127.0.0.1:8001`): todo `/api/*`
  (`/api/providers`, a API de leitura da UI e `/api/session`). Só sobe com `FACTORY_API_TOKEN`; sem ela
  o processo loga `FACTORY_API_TOKEN ausente: API privada desligada` e sobe só o público.
  `UI_PORT == PORT` impede a subida (`RuntimeError`). No compose, a 8001 é publicada só em `127.0.0.1`.

`run_servers` para os dois quando um sai (sinal, fim do `serve()` ou exceção; a exceção é propagada).
Os sinais SIGINT/SIGTERM são capturados uma vez por `serve()` (o `capture_signals` do uvicorn é
desligado nos dois servidores), porque o encadeamento de handlers do uvicorn reemite o sinal e
cancelaria o loop no meio do desligamento do outro servidor. Um segundo sinal força a saída.

**Autenticação** (`http_auth.py`): `auth_dependency(token)` aceita `Authorization: Bearer <token>` ou o
cookie `factory_session` (HMAC do token, validade de 30 dias; trocar o token invalida as sessões). O
cookie é `HttpOnly`, `SameSite=Strict`, `Path=/`, `Max-Age` de 30 dias e **sem `Secure`**, porque o app
privado é HTTP local. `POST /api/session` (`{"token": ...}`) cria a sessão, `GET` consulta e `DELETE`
encerra. Método inseguro (`POST`, `PUT`, `PATCH`, `DELETE`) autenticado por cookie exige o cabeçalho
`X-Factory-UI: 1` (anti-CSRF); com Bearer não. Corpo inválido no login dá 400 com mensagem fixa e o
token nunca é ecoado. Sem credencial válida: 401 com `WWW-Authenticate: Bearer`.

**Estáticos da UI (PER-55)**: `ui/spa.py::mount_spa(app, settings.ui_dist_dir)` roda por último em
`create_private_app`, depois de todos os `include_router`. Monta `/assets` (`StaticFiles`) e registra
`GET /{path:path}` sem auth: serve o arquivo do `dist` se existir e estiver dentro dele (`is_relative_to`,
contra path traversal) e, senão, o `index.html`, para a SPA abrir rotas profundas ao recarregar.
`/api/*` fica fora do fallback (404 JSON, não HTML 200). Só o app privado serve a UI; o público não. Sem
`<UI_DIST_DIR>/index.html` (default `frontend/dist`) nada é montado, o app sobe e só `/api/*` responde.
Não muda workflow nem activity: sem restrição de deploy.

### Contrato para a PER-53 (router de ações)

- **Onde montar:** em `create_private_app`, com `app.include_router(build_actions_router(settings.api_token, ...))`.
  Nunca em `create_app`, o app do túnel. Há um teste que garante que o app público não serve `/api/*`; a
  PER-53 acrescenta a rota dela a esse teste.
- **Como proteger:** `APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])`, o mesmo
  padrão dos routers atuais (`auth_dependency(token: str) -> Callable[[Request], None]`, em `http_auth`).
- **O que a dependência garante:** Bearer válido ou cookie `factory_session` válido e não expirado. Sem
  credencial, 401 com `WWW-Authenticate: Bearer`; `POST` por cookie sem `X-Factory-UI: 1`, 403. O front
  manda o cabeçalho em toda ação; `curl` com Bearer não precisa.
- **Estado do app:** `request.app.state.temporal` (cliente compartilhado), `request.app.state.settings`
  e `request.app.state.webhook_store` existem no app privado, como no público.
- **Testes:** `create_private_app(Settings(linear_webhook_secret="s", api_token=TOKEN, ...), temporal_client=fake)`
  e `AUTH = {"Authorization": f"Bearer {TOKEN}"}`, como os testes atuais.

## Sign-in dos provedores (PER-43)

Spike offline (2026-12-03): os valores abaixo vêm do binário da Claude Code CLI 2.1.335 (`strings` em
`~/.local/share/claude/versions/2.1.335`) e do código do Codex em `openai/codex`, tag `rust-v0.173.0`
(`codex-rs/login/src/...`). Nada foi enviado aos endpoints de autenticação e nenhuma credencial real foi
lida. O que depende de conta real está marcado "a confirmar com conta real".

### Claude (OAuth PKCE, código colado)

| Constante | Valor confirmado | Origem |
|---|---|---|
| `CLAUDE_CLIENT_ID` | `9d1c250a-e61b-44d9-88ed-5944d1962f5e` | CLI 2.1.335, config OAuth `prod` (`CLIENT_ID`) |
| `CLAUDE_AUTHORIZE_URL` | `https://claude.com/cai/oauth/authorize` (`CLAUDE_AI_AUTHORIZE_URL`; o `setup-token` usa `loginWithClaudeAi`). A CLI só usa `https://claude.ai/oauth/authorize` para alguns usuários de organização (flag `tengu_valiant_quilt`) | CLI 2.1.335, `$fi` (montagem da URL). `claude.ai/oauth/authorize` ainda responde: a confirmar com conta real |
| `CLAUDE_TOKEN_URL` | `https://platform.claude.com/v1/oauth/token` (não mais `console.anthropic.com`) | CLI 2.1.335, `TOKEN_URL` |
| `CLAUDE_REDIRECT_URI` | `https://platform.claude.com/oauth/code/callback` (`MANUAL_REDIRECT_URL`, usado no modo manual) | CLI 2.1.335, `YWa` |
| `CLAUDE_SCOPES` | `user:inference` (o `setup-token` roda com `inferenceOnly: true`, que pede só `[user:inference]`; o login completo pede mais escopos, incluindo `user:profile`) | CLI 2.1.335, `$fi` e `Lt` do `setup-token` |
| `CLAUDE_TOKEN_TTL_S` | `31536000` (365 dias), enviado como `expires_in` na troca | CLI 2.1.335, `X5e` (`setup-token` passa `expiresIn: X5e`) |

Parâmetros da URL de autorização (CLI 2.1.335, `$fi`): `code=true`, `client_id`, `response_type=code`,
`redirect_uri`, `scope` (separado por espaço), `code_challenge`, `code_challenge_method=S256`, `state`.

Troca do código (CLI 2.1.335, `YWa`): `POST` em `TOKEN_URL`, `Content-Type: application/json`, timeout de
30 s, corpo JSON `{grant_type: "authorization_code", code, redirect_uri, client_id, code_verifier, state,
expires_in}` (`expires_in` só no `setup-token`). A CLI trata `200` como sucesso, `401` como código
inválido (`oauth_exchange_invalid_code`) e qualquer outro status como erro HTTP. A resposta traz
`access_token`, `scope` e `expires_in` (a CLI lê `scope`; `refresh_token` pode vir no login completo).

Código colado (CLI 2.1.335): a página de callback mostra `<code>#<state>`; a CLI faz `split("#")` e recusa
texto sem as duas partes ou só com 4 a 10 dígitos (código de verificação, não o de autorização).

A confirmar com conta real: status do código recusado (a CLI só distingue `401`; o plano usa 400/401/403
como `invalid_code`), se `claude.ai/oauth/authorize` e `console.anthropic.com` ainda aceitam o fluxo, se o
token de 1 ano responde em `api/oauth/profile` (pedir `user:inference user:profile` também), TTL real do
código (para `CLAUDE_FLOW_TTL`) e se o corpo da resposta traz `expires_in` com o valor pedido.

### Codex (device code)

| Constante | Valor confirmado | Origem |
|---|---|---|
| `DEVICE_USERCODE_URL` | `https://auth.openai.com/api/accounts/deviceauth/usercode` | `codex-rs/login/src/device_code_auth.rs` linhas 68 e 167 (`{issuer}/api/accounts` + `/deviceauth/usercode`); `DEFAULT_ISSUER` em `server.rs:78` |
| `DEVICE_TOKEN_URL` | `https://auth.openai.com/api/accounts/deviceauth/token` | `device_code_auth.rs:107` |
| `DEVICE_VERIFY_URL` | `https://auth.openai.com/codex/device` | `device_code_auth.rs:175` |
| `DEVICE_REDIRECT_URI` | `https://auth.openai.com/deviceauth/callback` | `device_code_auth.rs:206` |
| `CLIENT_ID` | `app_EMoamEEZ73f0CkXaXp7hrann` (o mesmo de `codex_auth.py`) | `codex-rs/login/src/auth/manager.rs:1897` |
| Troca do código | `POST https://auth.openai.com/oauth/token`, `application/x-www-form-urlencoded`: `grant_type=authorization_code`, `client_id`, `code`, `redirect_uri`, `code_verifier` | `server.rs:714-745` (`TokenEncoding::Form`), `oauth/client.rs:79-95` |

Protocolo (`device_code_auth.rs`):

- `usercode`: `POST` JSON `{client_id}` (linhas 36-39 e 69-72). Resposta `{device_auth_id, user_code
  (alias `usercode`), interval}` (27-34). `interval` é **texto**: `deserialize_interval` faz
  `String::deserialize` e `parse::<u64>` (47-53); um número JSON falharia na CLI. O teste da CLI usa
  `"interval": "0"` (`tests/suite/device_code_login.rs:46`). Tratar `interval` aceitando texto e número.
  `404` significa "device code não habilitado" (83-88); outro não-2xx é falha (90-92).
- `token` (poll): `POST` JSON `{device_auth_id, user_code}` (41-45 e 112-124). `2xx` devolve
  `{authorization_code, code_challenge, code_verifier}` (55-60 e 127-129). `403` ou `404` = ainda pendente:
  espera `interval` e repete (131-140). Qualquer outro status é falha imediata (142-145). A CLI desiste
  depois de 15 min (`max_wait`, linha 108; o prompt diz "expires in 15 minutes", linha 155).
- Troca: usa `redirect_uri = {issuer}/deviceauth/callback` e o `code_verifier` devolvido no poll (202-215).
  Resposta: `{id_token, access_token, refresh_token}` (`server.rs:702-706`, `ExchangedTokens`).

Mapeamento de estados (do código da CLI): pendente = `403`/`404`; aprovado = `2xx` com `authorization_code`;
negado e expirado **não têm sinal definido no cliente**: qualquer outro status vira erro ("device auth failed
with status ..."), e a expiração só é decidida pelo relógio local de 15 min. O corpo de erro de negado e
expirado e o tipo de `error` (`access_denied`, `expired_token` ou outro) ficam **a confirmar com conta real**;
o plano deve tratar outro 4xx do poll como `failed` com `HTTP <status>` e só mapear `denied`/`expired` se o
spike real mostrar o código. Sobre `slow_down`: o cliente da CLI não o trata, então respeitar o `interval`
(o front consultando mais rápido recebe `pending` sem chamar a OpenAI) continua necessário.

Formato do `auth.json` gravado pela CLI (`server.rs:835-893`, `auth/storage.rs:52-77`, `token_data.rs:11-40`):
`auth_mode` (`"chatgpt"`, minúsculo, `codex-rs/protocol/src/auth.rs:7`), `OPENAI_API_KEY` (`null`),
`tokens` = `{id_token, access_token, refresh_token, account_id, oauth_provenance: {issuer, client_id},
login_owner_id}` e `last_refresh` (ISO 8601 UTC). `oauth_provenance` e `login_owner_id` são opcionais
(`serde(default)`), então o `auth.json` do plano (`OPENAI_API_KEY`, `tokens`, `last_refresh`) é aceito; vale
acrescentar `auth_mode: "chatgpt"` (como o `codex_auth.py` já grava) e, de preferência,
`oauth_provenance = {issuer: "https://auth.openai.com", client_id: <CLIENT_ID>}`. O `id_token` é gravado como
o JWT original (a CLI o lê em `IdTokenInfo`). `account_id` vem da claim `chatgpt_account_id` dentro de
`https://api.openai.com/auth` do `id_token` (`server.rs:162-167`).

A confirmar com conta real: status e corpo de negado e de expirado; se o poll devolve `2xx` uma única vez ou
permite repetir; o TTL real do `user_code` (a CLI assume 15 min); aceitação do `auth.json` montado à mão por
uma sessão do worker.
