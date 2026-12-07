# PER-53: Ações pela UI (responder, parar, aprovar merge sensível) — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Três `POST` no app privado (`/api/executions/{ref}/answer`, `/stop` e `/approve-merge`) que fazem no Linear a mesma escrita que a pessoa faria à mão: reply no thread da pergunta, issue para `Paused` e reply de confirmação do merge sensível.

**Architecture:** Um router novo (`ui/actions_api.py`) montado só em `create_private_app`, protegido por `auth_dependency`. Ele lê a pergunta aberta no SQLite (`events`), confere no Temporal se o workflow está rodando e escreve no Linear com funções simples em `linear/actions.py` (fora de activity, `httpx` puro via `LinearClient`). Nada manda signal ao Temporal: o reply volta pelo webhook (`parse_reply` → `handle_reply` → `human_answer`) e a pausa, pelo webhook de status (`should_pause` → `PauseIssueWorkflow`). Nenhum workflow muda.

**Tech Stack:** Python 3.12, FastAPI, httpx (`LinearClient`), SQLite (`ui/reads.py`), temporalio (só leitura do visibility), unittest.

**Spec:** issue PER-53 no Linear (https://linear.app/joao-vitor-zanardo/issue/PER-53). Contrato de autenticação: seção "Contrato para a PER-53" de `docs/superpowers/plans/2026-12-07-per-30-proteger-ui-e-api.md`.

## Branch e PR

- Worktree `/home/joaov/projects/software-factory-per53`, branch `feat/per-53-acoes-pela-ui`, criada a partir de `feat/per-30-proteger-ui-e-api`.
- **Base da PR:** `feat/per-30-proteger-ui-e-api` enquanto a PR #45 (PER-30) estiver aberta. Se a #45 já tiver sido mergeada quando a PR for aberta, rebase em `origin/main` e use base `main`. Confira com `gh pr view 45 --json state`.

## Decisões tomadas no planejamento

1. **Como a review interpreta a resposta ao merge sensível:** `review_workflow.py` (linhas ~375–395) aceita **qualquer** reply à pergunta pendente como confirmação do sha perguntado (`confirmed_shas.append(reviewed_sha)`), sem IA e sem parser. Por isso a UI posta um texto fixo e **nenhum workflow muda**: não há restrição de deploy com `review-issue-*` rodando.
2. **`/answer` recusa a pergunta de merge sensível** (409): com texto livre, a resposta aprovaria o merge sem a trava do sha. A UI usa `/approve-merge` nesse caso.
3. **"Aguardando resposta"** = existe pergunta aberta da issue no SQLite (`events`, `kind='question'`, `closed_at IS NULL`) **e** o workflow dela (`workflow_id` do evento) está `running` no Temporal. Pergunta aberta de workflow morto não recebe reply (ninguém leria). Com várias perguntas abertas, vale a mais recente.
4. **Idempotência:** o id do comentário é determinístico (UUID no formato v4 derivado da pergunta e da ação). Antes de criar, confere se o comentário já existe (`COMMENT_EXISTS_QUERY`). Se a criação falhar, confere de novo: se já existe, o clique concorrente venceu e a resposta é `already_posted`. O segundo clique de `/answer` com outro texto também não posta nada.
5. **Parar:** issue já em `Paused` devolve `already_paused` sem olhar o Temporal (a pausa pode estar em curso). Sem execução de etapa `running` (plan/implement/review), 409.
6. **Rodapé** em todo comentário da UI: `UI_FOOTER = "\n\n---\n_Enviado pela UI da software-factory._"`. Ele entra no texto que o workflow guarda como clarificação; é curto e não atrapalha.
7. `LINEAR_API_KEY` na `api` passa a ser usada também para escrita. Sem ela, as três rotas devolvem 503; o router continua montado (o front mostra o erro).

## Global Constraints

- Router de ações **só** em `create_private_app`; nunca em `create_app` (túnel).
- `APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])`. Com cookie, `POST` sem `X-Factory-UI: 1` → 403 (já garantido pela dependência).
- GitHub/Linear só com `httpx` puro (`linear/client.py`); sem SDK.
- Nenhum signal ao Temporal a partir da API; nenhum workflow ou activity muda.
- A API nunca devolve segredo (nem a `LINEAR_API_KEY`).
- Testes com `unittest`, Linear mockado com `httpx.MockTransport`, Temporal com `FakeVisibilityClient`.
- Status de pausa: `STATE_PAUSED = "Paused"` (`orchestration/models.py`). Nunca o status de cancelamento.
- Docs e mensagens de erro em português. Commits `feat: ... (PER-53)` / `docs: ... (PER-53)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Durante a task: `PYTHONPATH=src python3 -m unittest tests.test_<modulo>`; suíte completa (`PYTHONPATH=src python3 -m tests.parallel`) no fechamento de cada task.

## Contrato HTTP

| Rota | Corpo | 200 | Recusas |
|---|---|---|---|
| `POST /api/executions/{ref}/answer` | `{"text": "..."}` (após `strip()`, 1–10000 caracteres) | `{"status": "posted" \| "already_posted", "comment_id": "..."}` | 404 issue; 409 sem pergunta aberta, workflow parado ou pergunta `sensitive_merge`; 422 corpo |
| `POST /api/executions/{ref}/stop` | nenhum | `{"status": "paused" \| "already_paused"}` | 404 issue; 409 sem execução rodando ou status `Paused` inexistente no time |
| `POST /api/executions/{ref}/approve-merge` | `{"sha": "..."}` | `{"status": "posted" \| "already_posted", "comment_id": "...", "sha": "..."}` | 404 issue; 409 sem pergunta `sensitive_merge` aberta, workflow parado ou sha diferente; 422 corpo |

Comuns: 401/403 da autenticação; 503 sem `LINEAR_API_KEY` (`"LINEAR_API_KEY ausente: ações pela UI desligadas"`) ou com o Temporal fora (`TemporalUnavailable`); 502 se o Linear falhar (`ApplicationError` ou `httpx.HTTPError`), com `"Linear: <mensagem>"`. `{ref}` aceita identifier (`PER-1`) ou `issue_id`, como `GET /api/executions/{ref}` (`reads.find_issue`).

## Review Focus

1. **Dois cliques simultâneos:** os dois veem "não existe" e os dois criam com o mesmo id; o Linear recusa o segundo. Esperado: o segundo devolve `already_posted`, nunca 502. Teste na Task 1 (`test_reply_criacao_falha_mas_comentario_existe`).
2. **sha curto, com maiúsculas ou espaços:** a UI pode mandar `ABC123…` ou o sha abreviado. Esperado: compara `strip().lower()` com o sha completo do evento; prefixo não vale (409). Teste na Task 2 (`test_approve_sha_abreviado_recusa`, `test_approve_sha_maiusculo_aceita`).
3. **Pergunta aberta de workflow que já morreu** (worker caiu, evento não fechou): esperado 409, sem postar no Linear. Teste na Task 2 (`test_answer_workflow_parado_recusa`).
4. **Texto vazio, só espaços, não string ou corpo não JSON:** esperado 422 com mensagem fixa, sem chamar o Linear. Teste na Task 2 (`test_answer_corpo_invalido`).
5. **Linear fora ou chave inválida no meio da ação:** esperado 502 com mensagem, nunca 500 nem a chave na resposta. Teste na Task 2 (`test_answer_linear_falha_502`) e na Task 3 (`test_stop_linear_falha_502`).

---

### Task 1: Escrita no Linear fora de activity

**Files:**
- Create: `src/software_factory/linear/actions.py`
- Test: `tests/test_linear_actions.py` (novo)

**Interfaces:**
- Consumes: `LinearClient.execute` (`linear/client.py`); as queries `COMMENT_EXISTS_QUERY`, `COMMENT_CREATE_MUTATION`, `ISSUE_STATES_QUERY`, `UPDATE_STATE_MUTATION` importadas de `orchestration/linear_activities.py` (não duplicar o GraphQL).
- Produces (em `software_factory.linear.actions`):
  - `UI_FOOTER: str = "\n\n---\n_Enviado pela UI da software-factory._"`
  - `class LinearActionError(Exception)` — recusa de negócio (issue não encontrada, status inexistente); a mensagem vai ao cliente.
  - `action_comment_id(*parts: str) -> str` — `uuid.UUID(bytes=hashlib.sha256("\x1f".join(parts).encode()).digest()[:16], version=4)` em `str`. Determinístico e no formato v4 que o `commentCreate` aceita.
  - `async reply_comment(client: LinearClient, issue_id: str, parent_id: str, comment_id: str, body: str) -> bool` — `True` se criou, `False` se já existia. Cria com `{"id": comment_id, "issueId": issue_id, "parentId": parent_id, "body": body}`. Se a criação levantar `ApplicationError`, confere a existência de novo: existe → `False`; senão relança.
  - `@dataclass(frozen=True) class IssueStates: current: str; states: tuple[dict, ...]`
  - `async issue_states(client: LinearClient, issue_id: str) -> IssueStates` — `issue` nulo → `LinearActionError(f"issue {issue_id} não encontrada no Linear")`.
  - `async move_issue_to(client: LinearClient, issue_id: str, states: IssueStates, name: str) -> bool` — `False` se já está em `name` (sem mutation); nome inexistente no time → `LinearActionError(f"status {name!r} não existe no time da issue (há: {', '.join(...)})")`; `success` falso → `ApplicationError`. Comparação de nomes sem diferenciar maiúsculas, como `move_issue`.

- [ ] **Step 1: Escrever os testes que falham**

Mesmo padrão de `tests/test_linear_activities.py` (`httpx.MockTransport` com fila de respostas e lista de requests), em `unittest.IsolatedAsyncioTestCase`:

```python
def test_action_comment_id_deterministico_e_v4(self):
    a = action_comment_id("answer", "c-1")
    self.assertEqual(a, action_comment_id("answer", "c-1"))
    self.assertNotEqual(a, action_comment_id("answer", "c-2"))
    self.assertEqual(uuid.UUID(a).version, 4)

async def test_reply_cria_com_parent(self):
    self.responses = [{"data": {"issue": {"comments": {"nodes": []}}}},
                      {"data": {"commentCreate": {"success": True, "comment": {"id": "x"}}}}]
    self.assertTrue(await reply_comment(self.client, "iss", "c-1", "id-1", "oi"))
    sent = json.loads(self.requests[1].content)["variables"]["input"]
    self.assertEqual(sent, {"id": "id-1", "issueId": "iss", "parentId": "c-1", "body": "oi"})

async def test_reply_ja_existe_nao_cria(self):
    self.responses = [{"data": {"issue": {"comments": {"nodes": [{"id": "id-1"}]}}}}]
    self.assertFalse(await reply_comment(self.client, "iss", "c-1", "id-1", "oi"))
    self.assertEqual(len(self.requests), 1)

async def test_reply_criacao_falha_mas_comentario_existe(self):  # Review Focus 1
    self.responses = [{"data": {"issue": {"comments": {"nodes": []}}}},
                      {"errors": [{"message": "duplicate id"}]},
                      {"data": {"issue": {"comments": {"nodes": [{"id": "id-1"}]}}}}]
    self.assertFalse(await reply_comment(self.client, "iss", "c-1", "id-1", "oi"))

async def test_reply_criacao_falha_e_nao_existe_relanca(self):
    # mesma fila, a terceira resposta com nodes vazio → assertRaises(ApplicationError)

async def test_issue_states_nao_encontrada(self):
    # {"data": {"issue": None}} → assertRaises(LinearActionError)

async def test_move_para_paused(self):
    # states com "Paused" (id "state-paused"), current "In Progress" → True; variables {"id": "iss", "stateId": "state-paused"}

async def test_move_ja_em_paused_sem_mutation(self):
    # current "paused" (minúsculo) → False, nenhum request

async def test_move_status_inexistente(self):
    # sem "Paused" → LinearActionError com "'Paused' não existe no time da issue (há: To Do, ...)"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_linear_actions`
Expected: FAIL com `ModuleNotFoundError: software_factory.linear.actions`

- [ ] **Step 3: Implementar `linear/actions.py`** com as assinaturas do bloco Interfaces. Sem `activity.logger` (não há contexto de activity); use `logging.getLogger(__name__)`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_linear_actions tests.test_linear_activities`
Expected: OK

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/linear/actions.py tests/test_linear_actions.py
git commit -m "feat: escrita no Linear para as ações da UI (PER-53)"
```

---

### Task 2: Router de ações com responder e aprovar merge

**Files:**
- Create: `src/software_factory/ui/actions_api.py`
- Modify: `src/software_factory/api.py` (`create_private_app`: parâmetro novo e `include_router`)
- Modify: `tests/ui_fixtures.py` (`question_event` ganha `sha: str | None = None`, repassado ao `ExecutionEvent`)
- Modify: `tests/test_api_startup.py` (`test_publico_nao_serve_api`: as três rotas novas)
- Test: `tests/test_ui_actions_api.py` (novo)
- Docs: `README.md`, `docs/architecture.md`

**Interfaces:**
- Consumes: Task 1 (`UI_FOOTER`, `LinearActionError`, `action_comment_id`, `reply_comment`); `UiBackend` e `reads.readonly`/`reads.find_issue`/`reads.open_questions` (`ui/`); `runs_for_issue`, `TemporalUnavailable` (`ui/temporal_reads.py`); `STATUS_RUNNING` (`orchestration/issue_view.py`); `QuestionReason.SENSITIVE_MERGE` (`orchestration/models.py`).
- Produces:
  - `build_actions_router(token: str, backend: UiBackend, linear: LinearClient | None) -> APIRouter` em `software_factory.ui.actions_api`.
  - Helper interno `async _waiting_question(request, issue_id) -> dict` (pergunta aberta mais recente da issue cujo `workflow_id` tem run `running` em `runs_for_issue`; senão `HTTPException(409, "a issue não está aguardando resposta")`). A Task 3 reaproveita `_find_issue` e `_linear_errors` (context manager que mapeia `LinearActionError` → 409, `ApplicationError`/`httpx.HTTPError` → 502 `"Linear: <msg>"`, `TemporalUnavailable` → 503).
  - `create_private_app(..., linear_client: LinearClient | None = None)`: default `LinearClient(settings.linear_api_key)` se a chave existir, senão `None`; `app.include_router(build_actions_router(token, ui_backend, linear_client))`.

Textos fixos:
- Reply de `/answer`: `text.strip() + UI_FOOTER`; id `action_comment_id("answer", question["comment_id"])`.
- Reply de `/approve-merge`: `` f"Confirmo o merge do sha `{sha}`." + UI_FOOTER `` (sha completo do evento); id `action_comment_id("approve-merge", question["comment_id"], sha)`.
- 409 de `/answer` com pergunta sensível: `"pergunta de merge sensível: use /approve-merge"`.
- 409 de `/approve-merge`: sem pergunta sensível → `"não há confirmação de merge sensível pendente"`; sha diferente → `f"o sha perguntado agora é {sha_aberto}; houve push depois"`.
- 422: `'corpo inválido: envie {"text": "..."}'` e `'corpo inválido: envie {"sha": "..."}'`.

- [ ] **Step 1: Escrever os testes que falham**

`tests/test_ui_actions_api.py`: setup como `UiApiTestCase` de `tests/test_ui_api.py` (TOKEN, AUTH, banco temporário, `FakeVisibilityClient`), mais um `LinearClient("lin", transport=httpx.MockTransport(handler))` com fila de respostas, passado em `create_private_app(..., linear_client=...)`. Seed: `seed(self.db, issues=[issue_snapshot("abc", "PER-1")], events=[question_event("q1", "abc", workflow_id="implement-issue-abc")])` e `FakeVisibilityClient([fake_execution("implement-issue-abc", status=RUNNING, stage="implement")])` (ajuste os attrs ao que `stage_execution` exige para não devolver `None`).

```python
def test_answer_posta_reply_no_thread(self):
    self.linear_responses = [COMMENT_ABSENT, COMMENT_CREATED]
    r = self.post("/api/executions/PER-1/answer", {"text": "  use o caminho A "})
    self.assertEqual(r.status_code, 200)
    self.assertEqual(r.json()["status"], "posted")
    sent = self.linear_input(1)
    self.assertEqual(sent["parentId"], "c-q1")
    self.assertEqual(sent["issueId"], "abc")
    self.assertEqual(sent["body"], "use o caminho A" + UI_FOOTER)
    self.assertEqual(sent["id"], action_comment_id("answer", "c-q1"))

def test_answer_segundo_clique_nao_posta(self):
    self.linear_responses = [COMMENT_PRESENT]
    r = self.post("/api/executions/PER-1/answer", {"text": "outro texto"})
    self.assertEqual(r.json()["status"], "already_posted")
    self.assertEqual(len(self.linear_requests), 1)  # só a checagem

def test_answer_sem_pergunta_aberta_409(self):  # pergunta fechada por um evento answer com question_key="q1"
def test_answer_workflow_parado_recusa(self):  # Review Focus 3: execução COMPLETED → 409, zero requests ao Linear
def test_answer_pergunta_sensivel_recusa(self):  # reason="sensitive_merge" → 409 "use /approve-merge"
def test_answer_usa_pergunta_mais_recente(self):  # duas abertas (plan e implement rodando) → parentId da mais nova
def test_answer_corpo_invalido(self):  # Review Focus 4: subTest para b"x", {}, {"text": 1}, {"text": "  "}, {"text": "a"*10001} → 422, zero requests
def test_answer_issue_inexistente_404(self):
def test_answer_sem_linear_key_503(self):  # create_private_app sem linear_client e Settings sem linear_api_key
def test_answer_temporal_fora_503(self):  # FakeVisibilityClient(error=RPCError(...))
def test_answer_linear_falha_502(self):  # Review Focus 5: resposta HTTP 401 do Linear → 502, "lin" fora do corpo
def test_answer_cookie_sem_cabecalho_403(self):  # cookie de make_session_cookie(TOKEN, time.time()), sem X-Factory-UI
def test_answer_sem_auth_401(self):

def test_approve_posta_confirmacao_presa_ao_sha(self):
    # question_event("q2", "abc", workflow_id="review-issue-abc", reason="sensitive_merge", sha="a"*40, files=("CLAUDE.md",))
    r = self.post("/api/executions/PER-1/approve-merge", {"sha": "a" * 40})
    self.assertEqual(r.json(), {"status": "posted", "comment_id": action_comment_id("approve-merge", "c-q2", "a"*40), "sha": "a" * 40})
    self.assertEqual(self.linear_input(1)["body"], f"Confirmo o merge do sha `{'a'*40}`." + UI_FOOTER)

def test_approve_sha_diferente_recusa(self):  # {"sha": "b"*40} → 409 com "a"*40 na mensagem
def test_approve_sha_abreviado_recusa(self):  # Review Focus 2: {"sha": "a"*12} → 409
def test_approve_sha_maiusculo_aceita(self):  # Review Focus 2: {"sha": " " + "A"*40 + " "} → 200
def test_approve_sem_pergunta_sensivel_409(self):  # só pergunta "decision" aberta
def test_approve_segundo_clique_nao_posta(self):
```

Em `tests/test_api_startup.py::test_publico_nao_serve_api`, acrescente `("POST", "/api/executions/PER-1/answer")`, `("POST", "/api/executions/PER-1/stop")` e `("POST", "/api/executions/PER-1/approve-merge")` (esperado 404).

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_actions_api tests.test_api_startup`
Expected: FAIL (`ModuleNotFoundError: software_factory.ui.actions_api` / `create_private_app() got an unexpected keyword argument 'linear_client'`)

- [ ] **Step 3: Implementar `ui/actions_api.py` e montar em `create_private_app`**

Rotas `async`; SQLite em `asyncio.to_thread` com `reads.readonly(backend.db_path)`; Temporal de `request.app.state.temporal` a cada requisição (o lifespan o cria depois). Corpo lido com `await request.json()` e validado à mão (como `build_session_router`), para controlar a mensagem 422. A checagem de `linear is None` vem antes de tudo (503). Docstring do módulo no estilo de `ui/http_api.py`, dizendo que as rotas só escrevem no Linear e nunca sinalizam o Temporal.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_actions_api tests.test_api_startup tests.test_ui_api`
Expected: OK

- [ ] **Step 5: Docs**

- `README.md`: na tabela de env, `LINEAR_API_KEY` na `api` passa a "opcional: liga o Up next (leitura) e as ações pela UI (escrita: comentários e status)"; na seção da API privada, as rotas `answer` e `approve-merge` com o contrato acima e um exemplo `curl -X POST -H "Authorization: Bearer $FACTORY_API_TOKEN" -d '{"text": "..."}'`.
- `docs/architecture.md`: `linear/actions.py` e `ui/actions_api.py` na árvore de `src/`; parágrafo "Ações pela UI (PER-53)" com a decisão 1 (qualquer reply confirma o sha; sem mudança de workflow e sem restrição de deploy), a 2 e a 3.

- [ ] **Step 6: Suíte completa e commit**

Run: `PYTHONPATH=src python3 -m tests.parallel` → Expected: OK

```bash
git add src/software_factory/ui/actions_api.py src/software_factory/api.py tests/ui_fixtures.py tests/test_ui_actions_api.py tests/test_api_startup.py README.md docs/architecture.md
git commit -m "feat: responder pergunta e aprovar merge sensível pela UI (PER-53)"
```

---

### Task 3: Parar a execução (`/stop`)

**Files:**
- Modify: `src/software_factory/ui/actions_api.py`
- Test: `tests/test_ui_actions_api.py`
- Docs: `README.md`, `docs/architecture.md`

**Interfaces:**
- Consumes: Task 1 (`issue_states`, `move_issue_to`); Task 2 (`build_actions_router`, `_find_issue`, `_linear_errors`); `STATE_PAUSED` (`orchestration/models.py`); `runs_for_issue`, `STATUS_RUNNING`.
- Produces: rota `POST /api/executions/{ref}/stop` no mesmo router.

Ordem dentro da rota: `linear is None` → 503; `_find_issue` → 404; `issue_states` → se `current` já é `Paused` (sem diferenciar maiúsculas), `{"status": "already_paused"}`; se `Paused` não existe no time → 409 (mensagem de `move_issue_to`, conferida **antes** do Temporal); sem run `running` em `runs_for_issue` → 409 `"nenhuma execução rodando para esta issue"`; senão `move_issue_to(..., STATE_PAUSED)` → `{"status": "paused"}`. Não comenta na issue: o `PauseIssueWorkflow` já comenta ao parar as etapas.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_stop_move_para_paused(self):
    # run implement-issue-abc RUNNING; Linear: issue em "In Progress" com "Paused" no time, depois UPDATE_OK
    r = self.post("/api/executions/PER-1/stop")
    self.assertEqual(r.json(), {"status": "paused"})
    self.assertEqual(self.linear_variables(1), {"id": "abc", "stateId": "state-paused"})

def test_stop_ja_pausada(self):  # current "Paused" → already_paused, 1 request, Temporal nem consultado (FakeVisibilityClient(error=...) não quebra)
def test_stop_sem_execucao_rodando_409(self):  # run COMPLETED → 409, só a query de estados
def test_stop_status_paused_inexistente_409(self):  # time sem "Paused" → 409 com "não existe no time"
def test_stop_nunca_usa_status_de_cancelamento(self):  # time com "Canceled" e "Paused": stateId enviado é o de Paused
def test_stop_issue_inexistente_404(self):
def test_stop_temporal_fora_503(self):
def test_stop_linear_falha_502(self):  # Review Focus 5: HTTP 500 do Linear → 502
def test_stop_cookie_sem_cabecalho_403(self):
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_actions_api`
Expected: FAIL (404/405 na rota `/stop`)

- [ ] **Step 3: Implementar a rota** na ordem descrita acima.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_actions_api tests.test_api_startup`
Expected: OK

- [ ] **Step 5: Docs**

- `README.md`: rota `stop` no contrato da API privada. Diga que ela move a issue para `Paused` (PER-36), que a branch `factory/<ID>` e a PR ficam, que a retomada é voltar a issue para `To Do`, e que o status `Paused` precisa existir no time.
- `docs/architecture.md`: decisão 5 e o caminho `stop` → Linear `Paused` → webhook `should_pause` → `PauseIssueWorkflow`.

- [ ] **Step 6: Suíte completa e commit**

Run: `PYTHONPATH=src python3 -m tests.parallel` → Expected: OK

```bash
git add src/software_factory/ui/actions_api.py tests/test_ui_actions_api.py README.md docs/architecture.md
git commit -m "feat: parar a execução pela UI movendo a issue para Paused (PER-53)"
```

---

## Fechamento

- [ ] `PYTHONPATH=src python3 -m tests.parallel` verde.
- [ ] PR com base `feat/per-30-proteger-ui-e-api` (ou `main`, se a #45 já tiver sido mergeada; ver "Branch e PR"). Na descrição, diga que nenhum workflow mudou e que não há restrição de deploy.
