# PER-72: gravar se a sessão rodou por assinatura ou API key — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** cada linha de `sessions` grava `auth_kind` (`subscription` ou `api_key`), e a API da UI devolve esse campo no detalhe da sessão e nos nós da árvore do detalhe da execução, para o card "5-hour window" (PER-60) escolher entre a janela da assinatura e o custo pago.

**Architecture:** o provedor sabe com que credencial foi montado, então `ClaudeCodeProvider` e `CodexProvider` ganham a propriedade `auth_kind` (enum novo `AuthKind` em `providers/base.py`). `_run_session` → `_record_session` lê essa propriedade com um helper que nunca levanta e grava no `SessionRecord`. `TokenStore` sobe para o schema v5 com `ALTER TABLE sessions ADD COLUMN auth_kind TEXT` idempotente. `ui/reads.py` lê a coluna quando ela existe (`_optional`) e `ui/assemble._node_json` a expõe.

**Tech Stack:** Python 3.12, `sqlite3` (stdlib), FastAPI, `unittest`.

**Spec:** issue PER-72 (Linear) + `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md`, decisão 5.

## Global Constraints

- Valores do campo: exatamente `subscription` ou `api_key`; desconhecido = `NULL` / `null` no JSON.
- Migration idempotente: banco antigo ganha a coluna; sessões antigas ficam com `NULL`.
- Gravar o campo nunca derruba a sessão (nem impede a gravação dos tokens).
- Testes cobrem sessão por assinatura e por API key, em Claude e em Codex.
- Nada passa pelo payload do Temporal: nenhuma dataclass de `orchestration/models.py` muda, nenhuma assinatura de activity muda.
- Não editar helpers compartilhados (`tests/ui_fixtures.py`): use `dataclasses.replace(session_record(...), auth_kind=...)` nos testes.
- Em `docs/architecture.md`, mexer só nos parágrafos citados nas tasks (persistência dos tokens e API de leitura da UI).
- Docs e commits em português; commits `feat: <descrição> (PER-72)` / `docs: ... (PER-72)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Durante a task rode só o módulo afetado (`PYTHONPATH=src python3 -m unittest tests.test_<modulo>`); a suíte completa (`PYTHONPATH=src python3 -m tests.parallel`) só no fim.

## Review Focus

1. Provedor sem a propriedade `auth_kind` (fake de teste, provedor futuro) ou propriedade que levanta: a sessão grava tokens com `auth_kind = NULL` e não falha. → teste na Task 3.
2. Banco v4 já em produção com linhas: abrir o `TokenStore` duas vezes não falha, mantém as linhas com `auth_kind NULL` e grava `user_version = 5`. → teste na Task 2.
3. Leitura da UI contra banco sem a coluna `auth_kind` (worker ainda não atualizado, `connect_readonly` não migra): detalhe e árvore devolvem `auth_kind: null`, sem 500. → teste na Task 4.
4. Sessão ainda rodando (só `session_logs`, sem linha em `sessions`): `auth_kind` vem `null` no header e no nó, sem `KeyError`. → teste na Task 4.
5. Nó de `run_tests` na árvore não ganha `auth_kind` (não é sessão de IA). → teste na Task 4.

---

### Task 1: `auth_kind` nos provedores

**Files:**
- Modify: `src/software_factory/providers/base.py` (enum `AuthKind` perto de `SessionKind`; atributo no `AIProvider` e uma linha na docstring)
- Modify: `src/software_factory/providers/claude_code.py` (`ClaudeCodeProvider`)
- Modify: `src/software_factory/providers/codex.py` (`CodexProvider`)
- Test: `tests/test_claude_code_provider.py`, `tests/test_codex_provider.py`

**Interfaces:**
- Produces: `class AuthKind(StrEnum): SUBSCRIPTION = "subscription"; API_KEY = "api_key"` em `providers/base.py`; `AIProvider.auth_kind: AuthKind | None` (protocolo); `ClaudeCodeProvider.auth_kind` e `CodexProvider.auth_kind` como `@property -> AuthKind | None`.

- [ ] **Step 1: Testes que falham**

Em `tests/test_claude_code_provider.py`:

```python
def test_auth_kind_from_credential(self) -> None:
    self.assertEqual(ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, "/r").auth_kind, AuthKind.API_KEY)
    self.assertEqual(
        ClaudeCodeProvider({"CLAUDE_CODE_OAUTH_TOKEN": "t"}, "/r").auth_kind, AuthKind.SUBSCRIPTION
    )
    self.assertIsNone(ClaudeCodeProvider({}, "/r").auth_kind)
```

Em `tests/test_codex_provider.py` (use o helper `provider(**kwargs)` e o `CodexAuthFile` como nos testes existentes):

```python
def test_auth_kind_from_credential(self) -> None:
    self.assertEqual(provider(api_key="k").auth_kind, AuthKind.API_KEY)
    with tempfile.TemporaryDirectory() as d:
        p = provider(api_key=None, auth=CodexAuthFile(Path(d) / "auth.json"))
        self.assertEqual(p.auth_kind, AuthKind.SUBSCRIPTION)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_claude_code_provider tests.test_codex_provider`
Expected: FAIL (`ImportError: cannot import name 'AuthKind'`).

- [ ] **Step 3: Implementar**

- `AuthKind` em `base.py`; no protocolo `AIProvider`, `auth_kind: AuthKind | None` e na docstring: "`auth_kind` diz se a credencial é de assinatura ou API key (None = desconhecido)".
- Claude: `API_KEY` se `"ANTHROPIC_API_KEY"` está em `self._auth_env`, `SUBSCRIPTION` se `"CLAUDE_CODE_OAUTH_TOKEN"` está, senão `None`.
- Codex: `API_KEY` se `self._api_key is not None`, senão `SUBSCRIPTION` (o construtor já garante exatamente um de `api_key`/`auth`).

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_claude_code_provider tests.test_codex_provider`
Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/providers/base.py src/software_factory/providers/claude_code.py src/software_factory/providers/codex.py tests/test_claude_code_provider.py tests/test_codex_provider.py
git commit -m "feat: provedor diz se a credencial é de assinatura ou API key (PER-72)"
```

---

### Task 2: coluna `auth_kind` em `sessions` (schema v5)

**Files:**
- Modify: `src/software_factory/orchestration/token_store.py` (`SCHEMA_VERSION`, `_SCHEMA`, `SessionRecord`, `TokenStore.__init__`, `TokenStore.record`)
- Modify: `docs/architecture.md` (parágrafo "Schema v4 (`PRAGMA user_version`)…", ~linha 119)
- Test: `tests/test_token_store.py`

**Interfaces:**
- Produces: `SessionRecord.auth_kind: str | None = None` (último campo, depois de `round`; guarda o valor do `AuthKind`, `None` = desconhecido); `SCHEMA_VERSION = 5`; coluna `sessions.auth_kind TEXT`.

- [ ] **Step 1: Testes que falham**

Em `tests/test_token_store.py`:

```python
def test_records_auth_kind(self) -> None:
    self.store.record(dataclasses.replace(record("k1", "plan", usage()), auth_kind="api_key"))
    self.store.record(record("k2", "plan", usage()))
    conn = sqlite3.connect(self.path)
    self.addCleanup(conn.close)
    self.assertEqual(
        conn.execute("SELECT key, auth_kind FROM sessions ORDER BY key").fetchall(),
        [("k1", "api_key"), ("k2", None)],
    )

def test_migrates_v4_database_adding_auth_kind(self) -> None:
    # Banco v4: cria pelo store atual, tira a coluna e volta o user_version (como no teste do failover_from).
    path = str(Path(self._tmp.name) / "v4.db")
    TokenStore(path).record(record("old", "plan", usage()))
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE sessions DROP COLUMN auth_kind")
    conn.execute("PRAGMA user_version = 4")
    conn.commit()
    conn.close()
    TokenStore(path)
    TokenStore(path)  # idempotente
    conn = sqlite3.connect(path)
    self.addCleanup(conn.close)
    self.assertEqual(conn.execute("SELECT key, auth_kind FROM sessions").fetchall(), [("old", None)])
    self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 5)
```

Em `test_migrates_v3_database_keeping_rows`, troque o `4` fixo de `user_version` por `SCHEMA_VERSION`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_token_store`
Expected: FAIL (`TypeError: ... unexpected keyword argument 'auth_kind'`).

- [ ] **Step 3: Implementar**

- `auth_kind TEXT` no fim do `CREATE TABLE sessions` de `_SCHEMA`; `SCHEMA_VERSION = 5`.
- No `__init__`, no mesmo laço que adiciona `session_kind`/`round`, inclua `("auth_kind", "TEXT")` (o laço já checa `columns`, então é idempotente).
- `record`: inclua `auth_kind` na lista de colunas e nos valores do `INSERT OR IGNORE`.
- Comentário do campo no dataclass: `# AuthKind da credencial da sessão (PER-72); None = desconhecido`.
- Docs: no parágrafo do schema em `docs/architecture.md`, troque "Schema v4" por "Schema v5" e acrescente: "na v5 (PER-72), `auth_kind` em `sessions` (`subscription` ou `api_key`, da credencial do provedor usada na sessão; registro anterior fica `NULL`)". Acrescente ao fim do parágrafo: "**Deploy PER-72:** só schema (coluna nova anulável, `INSERT` nomeia as colunas); nenhuma activity ou workflow muda, então não precisa esperar workflows terminarem."

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_token_store`
Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/token_store.py tests/test_token_store.py docs/architecture.md
git commit -m "feat: coluna auth_kind em sessions, schema v5 (PER-72)"
```

---

### Task 3: `_run_session` grava o `auth_kind`

**Files:**
- Modify: `src/software_factory/orchestration/activities.py` (helper novo perto de `_plausible_reset`; `SandboxActivities._record_session`, ~linha 924)
- Modify: `docs/architecture.md` (só se a linha de `activities.py` na árvore de `src/` citar o registro de tokens: acrescente "e `auth_kind`")
- Test: `tests/test_activities.py` (classe `TestSandboxActivities`, junto de `test_session_record_uses_session_provider`)

**Interfaces:**
- Consumes: `AIProvider.auth_kind` (Task 1); `SessionRecord.auth_kind` (Task 2).
- Produces: `def _auth_kind(provider: AIProvider) -> str | None` em `activities.py`.

- [ ] **Step 1: Testes que falham**

Use `self.new_store()` e `self.with_store(store, provider=...)` que já existem. Helper local no teste:

```python
def stored_auth_kinds(self, store: TokenStore) -> list[str | None]:
    conn = sqlite3.connect(store._path)
    self.addCleanup(conn.close)
    return [row[0] for row in conn.execute("SELECT auth_kind FROM sessions")]
```

Quatro casos, todos rodando `implement_plan` (`ImplementRequest("sbx-1", ISSUE, TARGET)`):

```python
async def test_auth_kind_claude_api_key(self) -> None:
    # provider=ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, REPO_DIR); stdout = stream(INIT_EVENT, ASSISTANT_EVENT, RESULT_EVENT_OK)
    self.assertEqual(self.stored_auth_kinds(store), ["api_key"])

async def test_auth_kind_claude_subscription(self) -> None:
    # provider=ClaudeCodeProvider({"CLAUDE_CODE_OAUTH_TOKEN": "oat"}, REPO_DIR)
    self.assertEqual(self.stored_auth_kinds(store), ["subscription"])

async def test_auth_kind_codex_api_key(self) -> None:
    # provider=CodexProvider(model="gpt-6.2-sol", repo_dir=REPO_DIR, api_key="ck"); responses = {"codex exec": CODEX_SESSION_OK}
    self.assertEqual(self.stored_auth_kinds(store), ["api_key"])

async def test_auth_kind_codex_subscription(self) -> None:
    # provider=CodexProvider(model="gpt-6.2-sol", repo_dir=REPO_DIR, auth=FakeCodexAuth()),
    # FakeCodexAuth local com `async def current_text(self) -> str` (devolve "{}") e
    # `async def write_back(self, text: str) -> None` (não faz nada); responses = {"codex exec": CODEX_SESSION_OK}
    self.assertEqual(self.stored_auth_kinds(store), ["subscription"])
```

E o Review Focus 1:

```python
async def test_auth_kind_failure_still_records_session(self) -> None:
    # provider=ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, REPO_DIR), com
    # mock.patch.object(ClaudeCodeProvider, "auth_kind", new_callable=mock.PropertyMock, side_effect=RuntimeError("x"))
    result = await env.run(activities.implement_plan, ImplementRequest("sbx-1", ISSUE, TARGET))
    self.assertEqual(result, SessionResult("Ok."))
    self.assertEqual(self.stored_auth_kinds(store), [None])
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_activities`
Expected: os quatro primeiros falham com `[None] != ['api_key']` etc.; o último já passa ou falha com a sessão sem linha.

- [ ] **Step 3: Implementar**

- `_auth_kind(provider)`: `getattr(provider, "auth_kind", None)` dentro de `try/except Exception` (loga `activity.logger.warning("falha ao ler o tipo de credencial da sessão", exc_info=True)` e devolve `None`); devolve `str(value)` (o `.value` do enum) ou `None`.
- Em `_record_session`, passe `auth_kind=_auth_kind(session.provider)` ao `SessionRecord`. O helper não levanta, então uma falha aqui não perde a linha de tokens.
- Atualize a docstring de `_run_session`: "grava os tokens com o tipo (`access.kind`), a rodada e o `auth_kind` da credencial".

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_activities`
Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration/activities.py tests/test_activities.py docs/architecture.md
git commit -m "feat: _run_session grava se a sessão foi por assinatura ou API key (PER-72)"
```

---

### Task 4: API expõe `auth_kind`

**Files:**
- Modify: `src/software_factory/ui/reads.py` (`session_nodes`, `_HEADER_EMPTY`, `_session_usage`, `session_header`)
- Modify: `src/software_factory/ui/assemble.py` (`_node_json`, ramo de sessão de IA)
- Modify: `docs/architecture.md` (seção "API de leitura da UI (PER-29, parte 1)", item **Rotas**)
- Test: `tests/test_ui_reads.py`, `tests/test_ui_assemble.py`, `tests/test_ui_api.py`

**Interfaces:**
- Consumes: coluna `sessions.auth_kind` (Task 2).
- Produces: chave `"auth_kind": str | None` nos dicts de `session_nodes` e `session_header`; no JSON de `GET /api/sessions/{key}` e nos nós de sessão de IA de `runs[].runs[].sessions[]` em `GET /api/executions/{ref}`.

- [ ] **Step 1: Testes que falham**

`tests/test_ui_reads.py` (importe `dataclasses`; `seed`/`session_record`/`session_log` já vêm de `tests.ui_fixtures`):

```python
class AuthKindReadsTest(ReadTestCase):
    def test_auth_kind_no_no_e_no_header(self) -> None:
        seed(self.db,
             sessions=[dataclasses.replace(session_record("s1"), auth_kind="api_key"),
                       dataclasses.replace(session_record("s2"), auth_kind="subscription"),
                       session_record("s3")],
             logs=[session_log("s1", log_path="/l/s1.jsonl"),
                   session_log("viva", started_at="2026-12-05T11:00:00+00:00", finished_at=None)])
        with readonly(self.db) as conn:
            nodes = {n["key"]: n for n in session_nodes(conn, "abc")}
            self.assertEqual(session_header(conn, "s1")["auth_kind"], "api_key")   # ramo session_logs
            self.assertEqual(session_header(conn, "s2")["auth_kind"], "subscription")  # ramo só sessions
            self.assertIsNone(session_header(conn, "viva")["auth_kind"])  # Review Focus 4
        self.assertEqual({k: n["auth_kind"] for k, n in nodes.items()},
                         {"s1": "api_key", "s2": "subscription", "s3": None, "viva": None})

    def test_auth_kind_banco_sem_coluna(self) -> None:  # Review Focus 3
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(OLD_DDL)
        with readonly(self.db) as conn:
            (node,) = session_nodes(conn, "abc")
            self.assertIsNone(node["auth_kind"])
            self.assertIsNone(session_header(conn, "s1")["auth_kind"])
```

`tests/test_ui_assemble.py` (classe `RunTreeTest`, helper `node(...)` existente):

```python
def test_no_de_sessao_expoe_auth_kind(self) -> None:
    tests = [{"key": "t1", "stage": "implement", "workflow_id": "implement-issue-a", "run_id": "r1",
              "activity": "run_tests", "kind": "run_tests", "started_at": at(1).isoformat(),
              "finished_at": at(0.5).isoformat(), "status": "failed", "exit_code": 1,
              "failing_count": 3, "failure_summary": "s", "has_log": False}]
    tree = run_tree([], [node("s1", auth_kind="api_key"), node("s2", start=at(1.5))], tests, NOW)
    by_key = {s["key"]: s for s in tree[0]["runs"][0]["sessions"]}
    self.assertEqual(by_key["s1"]["auth_kind"], "api_key")
    self.assertIsNone(by_key["s2"]["auth_kind"])
    self.assertNotIn("auth_kind", by_key["t1"])  # Review Focus 5
```

`tests/test_ui_api.py` (classe `SessionTest`; seed próprio, sem mexer em `seed_session`):

```python
def test_cabecalho_auth_kind(self) -> None:
    seed(self.db, issues=[issue_snapshot("a", "PER-1", "Primeira")],
         sessions=[dataclasses.replace(session_record("s-key", "a"), auth_kind="subscription")])
    self.assertEqual(self.get("/api/sessions/s-key")["auth_kind"], "subscription")
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_reads tests.test_ui_assemble tests.test_ui_api`
Expected: FAIL (`KeyError: 'auth_kind'`).

- [ ] **Step 3: Implementar**

- `reads.py`: nos dois `SELECT ... FROM sessions` (`session_nodes` e `_session_usage`) acrescente `{_optional(cols, 'auth_kind')}`; em `session_nodes` grave `"auth_kind": row["auth_kind"]` no nó de `sessions`, e o `setdefault` do ramo `session_logs` começa com `"auth_kind": None` (o `node.update` não mexe nele). `_HEADER_EMPTY` ganha `"auth_kind": None`; no ramo `session_logs` de `session_header` use `usage["auth_kind"] if usage else None`, e no ramo só `sessions`, `usage["auth_kind"]`. `test_runs` fica com o `None` do `_HEADER_EMPTY`.
- `assemble.py`: no `else` (sessão de IA) de `_node_json`, `data["auth_kind"] = node.get("auth_kind")`.
- Docs: no item **Rotas** da seção da API de leitura, depois da lista de rotas, acrescente: "`/api/sessions/{key}` e os nós de sessão de IA da árvore do detalhe trazem `auth_kind` (`subscription`, `api_key` ou `null` = sessão anterior à PER-72, ainda rodando ou banco sem a coluna); o card \"5-hour window\" (PER-60) escolhe por ele entre a janela da assinatura e o custo da sessão."

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_ui_reads tests.test_ui_assemble tests.test_ui_api`
Expected: OK.

- [ ] **Step 5: Suíte completa**

Run: `PYTHONPATH=src python3 -m tests.parallel`
Expected: tudo OK.

- [ ] **Step 6: Commit**

```bash
git add src/software_factory/ui/reads.py src/software_factory/ui/assemble.py tests/test_ui_reads.py tests/test_ui_assemble.py tests/test_ui_api.py docs/architecture.md
git commit -m "feat: API da UI expõe o auth_kind da sessão (PER-72)"
```

---

## Decisões para revisão

Decisões tomadas sem o usuário (sessão autônoma):

1. **De onde vem o valor:** do provedor (`AIProvider.auth_kind`), não de reler a credencial no registry em `_record_session`. O provedor já foi montado com a credencial certa (`registry.build`) e o caminho com `provider` fixo dos testes também funciona. Reler o registry no fim da sessão poderia pegar uma credencial trocada no meio dela.
2. **Mapeamento:** `CredentialKind.ACCOUNT` (token OAuth do Claude, `auth.json` da conta ChatGPT do Codex) → `subscription`; `CredentialKind.API_KEY` → `api_key`. O nome no banco segue a issue (`subscription`), não o `account` do `CredentialKind`.
3. **Só `sessions`, não `session_logs`:** a issue pede a coluna em `sessions`. Uma sessão ainda rodando não tem linha em `sessions`, então vem com `auth_kind: null`. Ela também ainda não tem amostra da janela (`session_windows` só é gravada no fim), então o card não teria o que mostrar de qualquer jeito. Se a PER-60 precisar do valor durante a sessão, a saída é gravar `auth_kind` também no `_start_session_log` (issue nova).
4. **Exposto também na árvore do detalhe da execução** (`_node_json`), além de `/api/sessions/{key}`: o card segue a sessão selecionada na árvore (decisão 5 da spec), e assim o front não precisa de uma requisição a mais por clique. Nó de `run_tests` não ganha o campo.
5. **Schema v5** com `ALTER TABLE` no laço que já existe, como na v4. Nada de `user_version` novo em outras tabelas.
6. **Sem backfill:** as sessões antigas ficam `NULL`, como a issue pede. Inferir pelo provedor/config atual daria um valor que pode estar errado.
7. **Deploy:** só muda o schema; nenhuma assinatura de activity nem sequência de workflow muda, então o deploy não precisa esperar `plan-`/`implement-`/`review-issue-*` terminarem (registrado na Task 2).
8. **Paralelismo com PER-70/PER-71:** o plano não toca `tests/ui_fixtures.py` e, em `docs/architecture.md`, só mexe nos parágrafos do schema de tokens e das rotas da API. Se outra task também subir o `SCHEMA_VERSION` do `token_store.py`, o merge que chegar depois precisa renumerar.
