# Agent Instructions

Software factory experimental: issue do Linear → plano → implementação → review → PR, orquestrado
pelo Temporal, com Claude Code/Codex rodando em sandboxes E2B.

## Package Manager
- Use **uv** (Python 3.12+): `uv venv .venv && source .venv/bin/activate && uv pip install -e ".[dev]"`

## Commands
| Task | Command |
|------|---------|
| Teste de um módulo | `PYTHONPATH=src python3 -m unittest tests.test_<modulo>` |
| Todos os testes (paralelo, ~25 s) | `PYTHONPATH=src python3 -m tests.parallel` |
| Todos os testes (sequencial, ~60 s) | `PYTHONPATH=src python3 -m unittest discover -s tests` |
| Temporal local | `temporal server start-dev --db-filename temporal.db` |
| Worker | `software-factory-worker` |
| Servidor de webhooks | `software-factory` |
| Provedores/credenciais | `software-factory-providers show` |
| KPIs de consumo | `software-factory-kpis` |
| Backfill dos metadados das issues | `software-factory-backfill` |
| Front em dev | `cd frontend && npm run dev` |
| Testes do front | `cd frontend && npm test` |
| Tudo em containers | `docker compose up --build` |

## External References
| Need | File |
|------|------|
| Stack, estrutura de `src/` e comportamento dos workflows | `docs/architecture.md` |
| Setup, variáveis de ambiente, Docker, GitHub App | `README.md` |
| Spike do Codex CLI | `docs/codex-cli-spike.md` |
| Planos e specs | `docs/superpowers/plans/`, `docs/superpowers/specs/` |

## Stack definida
- Front: SPA React + Vite (TypeScript). O `vite build` gera estáticos servidos pelo FastAPI (`StaticFiles` + fallback para `index.html`) no app privado, nunca no túnel público; em dev o Vite faz proxy de `/api` para o uvicorn.
- O front só fala com `/api/*`; nada de SQLite, Temporal ou Linear direto do browser.
- Ao vivo: polling. Log pelo cursor de `GET /api/sessions/{key}/log?cursor=` (`next_cursor`, `done`); listas e detalhe recarregam em intervalo fixo enquanto houver issue rodando. Sem SSE/WebSocket.
- Gráficos: componentes próprios em CSS/SVG (barra horizontal, barra empilhada, sparkline) com a paleta do DS; sem biblioteca de gráficos.
- Textos derivados (Usage, dica de retomada do Failed) vêm prontos da API; o front não monta regra de negócio.
- Decisões e pendências do mock: `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md`.

## Temporal
- Workflows determinísticos: sem I/O, rede, `datetime.now()`, `random` ou threads; use `workflow.now()`/`workflow.random()`.
- Todo efeito externo (Linear, GitHub, E2B, Claude/Codex) fica em activity, com timeout e retry policy explícitos.
- Activities longas usam heartbeat.
- Activities são idempotentes: cheque se branch/PR/comentário já existe antes de criar.
- Entradas e saídas de workflows e activities são `dataclass`es (`orchestration/models.py`).
- Módulo de workflow que importa `models` também usado fora do sandbox: importe com `workflow.unsafe.imports_passed_through()`, senão `isinstance` quebra e a workflow task repete para sempre.
- Activities que escrevem no GitHub usam `WAIT_CANCELLATION_COMPLETED` e `try/finally: raise_if_cancelled()`.
- Mudança de assinatura de activity ou da sequência de um workflow só pode ir a deploy sem `plan-`, `implement-` ou `review-issue-*` rodando; registre isso em `docs/architecture.md`.

## Key Conventions
- GitHub e Linear são chamados com `httpx` puro (`github/client.py`, `linear/client.py`); não adicione SDK.
- Toda sessão de IA passa por `AIProvider` (`providers/base.py`); não monte comando `claude`/`codex` fora dos provedores.
- Log de sessão e de testes: `orchestration/session_log.py` (writer, redação) + `log_store.py` (`session_logs`/`test_runs`); gravar o log nunca derruba a sessão; o log nunca passa pelo payload do Temporal.
- Pergunte antes de introduzir tecnologia nova; deploy ainda não está definido.
- Testes: `unittest`; workflows herdam de `SharedTemporalTestCase` (`tests/temporal_env.py`: um servidor time-skipping por classe, worker e task queue por teste; cancelamento com activity em voo usa `isolated_client()`) com activities mockadas; fixtures do Linear em `tests/payloads.py`.
- Durante uma task, rode só o módulo de teste afetado (`PYTHONPATH=src python3 -m unittest tests.test_<modulo>`); a suíte completa (`python3 -m tests.parallel`) só no fechamento da task e no fim do plano.
- Segredos só em env/`.env`; nunca commitar `.env`, `secrets/` ou `token_usage.db`.
- Rodar a CLI de provedores contra o compose: `docker compose run --rm -T worker software-factory-providers ...` (o host usa outro banco).
- Ao mudar comandos, stack ou comportamento, atualize `README.md` e `docs/architecture.md`.
- Banco compartilhado (`TOKEN_USAGE_DB`, WAL): o worker grava a execução; a `api` grava só config/credenciais de provedores e `factory_state` (último webhook); leituras da UI via `storage.connect_readonly`.
- Limite de cada provedor (motivos `five_hour`/`seven_day`/`api_credit`/`unknown`) fica em `provider_limits` no `TOKEN_USAGE_DB`; gravado e limpo só por `_run_session` (`providers/limit_store.py`).
- Provedor de cada sessão sai de `choose_provider` (`providers/selection.py`: config + `provider_limits`); limite sem `resetsAt` vira espera indefinida a cada `CREDIT_RETRY_INTERVAL`, sem teto.
- Dois apps no processo `software-factory`: o público (`api.create_app`, `PORT`, túnel) só com `/webhooks/linear` e `/health`; o privado (`api.create_private_app`, `UI_PORT`, só local) com todo `/api/*`, ligado por `FACTORY_API_TOKEN`. Rota nova de UI/API vai no app privado, com `Depends(http_auth.auth_dependency(token))` (Bearer ou cookie `factory_session`; ação por cookie exige `X-Factory-UI: 1`); nunca devolve segredo e nunca renova o auth.json do Codex.
- Docs, comentários de issue e commits em português.

## Git
- Branch principal: `main`; branches `feat/per-<n>-<slug>`.
- Commits: `<tipo>: <descrição> (PER-<n>)`, tipos `feat`, `fix`, `docs`.

## Commit Attribution
AI commits MUST include:
```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```
