# PER-30: UI e API fora do túnel e com autenticação — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** tirar a UI e todo o `/api` do túnel ngrok, num segundo servidor só local, e exigir autenticação neles com o `FACTORY_API_TOKEN`, por Bearer ou por um cookie de sessão httpOnly obtido num login.

**Architecture:** o `software-factory` sobe dois `uvicorn.Server` no mesmo processo e no mesmo event loop. O **app público** (`create_app`, `PORT` 8000, o que o ngrok encaminha) fica só com `/webhooks/linear`, `/health` e a reconciliação no startup. O **app privado** (`create_private_app`, `UI_PORT` 8001, bind `127.0.0.1` fora do Docker) recebe `/api/providers`, a API de leitura da UI e as rotas de sessão. Ele só sobe com `FACTORY_API_TOKEN`. Todas as rotas privadas usam uma única dependência, `http_auth.auth_dependency(token)`, que aceita Bearer **ou** o cookie `factory_session` (`<expira_em>.<HMAC-SHA256>`, só stdlib). O cliente do Temporal é conectado uma vez e compartilhado entre os dois apps.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, `hmac`/`hashlib` da stdlib, unittest + `fastapi.testclient`. Nenhuma dependência nova.

**Spec:** issue PER-30 no Linear (https://linear.app/joao-vitor-zanardo/issue/PER-30/proteger-a-ui-e-a-api-fora-do-tunel-publico-e-com-autenticacao) mais as decisões do usuário no planejamento (2026-12-07): **2 portas num processo** e **cookie HMAC com validade**. Não há outro documento de spec. Este plano registra as decisões.

## Critérios de aceite (da issue)

1. A UI e o `/api` não respondem pelo túnel: porta separada, que o ngrok não encaminha.
2. Autenticação em tudo que não for `/webhooks/linear` e `/health`, com o mesmo `FACTORY_API_TOKEN` da PER-42. Sem token configurado, a API fica desligada.
3. O front guarda o token de um jeito simples: login com o token, gravado num cookie httpOnly.
4. Um teste garante que o `/webhooks/linear` continua acessível sem autenticação.
5. README e CLAUDE.md atualizados (e `docs/architecture.md`, regra do CLAUDE.md).

## Global Constraints

- Sem dependência nova: nada de `itsdangerous`, `python-multipart` nem SDK. O login lê JSON com `await request.json()`.
- Nunca ecoar o token. Corpo inválido no login devolve 400 com mensagem fixa, nunca o 422 padrão do FastAPI, que repete o corpo. Mesmo padrão de `providers/http_api.py` (`_MSG_CODE_BODY`).
- Comparações de segredo com `hmac.compare_digest`.
- Nome do cookie: `factory_session`. Validade: `SESSION_TTL_SECONDS = 30 * 24 * 3600`. Atributos: `HttpOnly`, `SameSite=Strict`, `Path=/`, `Max-Age` igual à validade, sem `Secure` (o app privado é HTTP local; documentar).
- Cabeçalho anti-CSRF: `X-Factory-UI: 1`, exigido só em métodos inseguros (`POST`, `PUT`, `PATCH`, `DELETE`) autenticados **por cookie**. Bearer não precisa dele.
- Variáveis novas: `UI_HOST` (default `127.0.0.1`) e `UI_PORT` (default `8001`). `UI_PORT == PORT` impede a subida com `RuntimeError`.
- Docs, comentários e commits em português. Commits `feat: ... (PER-30)` / `docs: ... (PER-30)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Durante cada task, rode só os módulos de teste afetados. A suíte completa (`PYTHONPATH=src python3 -m tests.parallel`) roda no fim da Task 3.

## Contrato para a PER-53 (router de ações)

A PER-53 monta um router de ações sobre o que esta task cria. O contrato é este:

- **Onde montar:** em `create_private_app` (`src/software_factory/api.py`), com `app.include_router(build_actions_router(settings.api_token, ...))`. **Nunca** em `create_app`, que é o app do túnel. A Task 2 tem um teste que garante que o app público não serve `/api/*`. A PER-53 deve acrescentar a rota dela a esse teste.
- **Como proteger:** `APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])`, o mesmo padrão dos routers atuais. `auth_dependency(token: str) -> Callable[[Request], None]` vem de `software_factory.http_auth`.
- **O que a dependência garante:** a requisição tem `Authorization: Bearer <FACTORY_API_TOKEN>` ou um cookie `factory_session` válido e não expirado. Sem credencial válida, devolve 401 com `WWW-Authenticate: Bearer`. Nos `POST` autenticados por cookie, sem `X-Factory-UI: 1`, devolve 403. O front da UI manda esse cabeçalho em toda ação; quem usa `curl` com Bearer não precisa.
- **Estado do app:** `request.app.state.temporal` (cliente do Temporal compartilhado), `request.app.state.settings` e `request.app.state.webhook_store` existem no app privado, como no público.
- **Testes:** montar com `create_private_app(Settings(linear_webhook_secret="s", api_token=TOKEN, ...), temporal_client=fake)` e autenticar com `AUTH = {"Authorization": f"Bearer {TOKEN}"}`, como os testes atuais.

## Review Focus

1. Corpo do login malformado (não JSON, sem `token`, `token` que não é string): 400 com mensagem fixa, sem o token na resposta. Teste na Task 1.
2. Cookie adulterado, expirado ou lixo (sem ponto, `expira_em` não numérico, HMAC de outro token): 401, nunca 500. Teste na Task 1.
3. Troca do `FACTORY_API_TOKEN`: cookies emitidos com o token antigo deixam de valer. Teste na Task 1.
4. `POST`/`PUT` com cookie vindo de outra origem em `localhost` (o `SameSite` ignora a porta, então o Temporal UI em `:8233` é "same-site"): 403 sem `X-Factory-UI`. Teste na Task 2 (PUT de `/api/providers`).
5. SIGINT/SIGTERM ou falha de um dos servidores: os dois param e o processo sai, sem deixar a porta 8000 de pé com a 8001 morta. Teste na Task 3 (`run_servers`).

---

### Task 1: Sessão por cookie e dependência única de autenticação

**Files:**
- Modify: `src/software_factory/http_auth.py`
- Test: `tests/test_http_auth.py` (novo)

**Interfaces:**
- Consumes: nada de outras tasks.
- Produces (em `software_factory.http_auth`):
  - `SESSION_COOKIE = "factory_session"`, `SESSION_TTL_SECONDS = 30 * 24 * 3600`, `CSRF_HEADER = "x-factory-ui"`
  - `make_session_cookie(token: str, now: float) -> str`: devolve `f"{exp}.{hexdigest}"`, com `exp = int(now) + SESSION_TTL_SECONDS` e `hexdigest = hmac.new(token.encode(), f"factory-ui-session:{exp}".encode(), "sha256").hexdigest()`
  - `valid_session_cookie(token: str, value: str | None, now: float) -> bool`
  - `auth_dependency(token: str, clock: Callable[[], float] = time.time) -> Callable[[Request], None]`
  - `build_session_router(token: str, clock: Callable[[], float] = time.time) -> APIRouter`, com as rotas:
    - `POST /api/session`, corpo JSON `{"token": "..."}`: token certo devolve 204 e `Set-Cookie`; token errado, 401; corpo inválido, 400 `"corpo inválido: envie {\"token\": \"...\"}"`.
    - `GET /api/session`: 204 com credencial válida (a mesma `auth_dependency`), senão 401. É o "estou logado?" do front.
    - `DELETE /api/session`: 204, apaga o cookie (`Max-Age=0`). Não exige autenticação.
  - `bearer_dependency` **é removida**. A Task 2 troca todos os usos, para não sobrar um segundo esquema.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/test_http_auth.py`, monte um `FastAPI()` mínimo com `build_session_router(TOKEN, clock=lambda: self.now)` e uma rota de teste `GET /api/x` e `POST /api/x` com `dependencies=[Depends(auth_dependency(TOKEN, clock=lambda: self.now))]`. `TOKEN = "t" * 32`, `self.now = 1_800_000_000.0`.

```python
class CookieTest(unittest.TestCase):
    def test_cookie_roundtrip(self):
        value = make_session_cookie(TOKEN, NOW)
        self.assertTrue(valid_session_cookie(TOKEN, value, NOW + SESSION_TTL_SECONDS - 1))
        self.assertFalse(valid_session_cookie(TOKEN, value, NOW + SESSION_TTL_SECONDS))
        self.assertNotIn(TOKEN, value)

    def test_cookie_de_outro_token_invalido(self):  # Review Focus 3
        self.assertFalse(valid_session_cookie("u" * 32, make_session_cookie(TOKEN, NOW), NOW))

    def test_cookie_lixo_invalido(self):  # Review Focus 2
        for value in (None, "", "abc", "x.y", "1.", ".abc", f"{int(NOW)+10}.{'0'*64}", "1e9.abc"):
            with self.subTest(value=value):
                self.assertFalse(valid_session_cookie(TOKEN, value, NOW))

class SessionRouteTest(unittest.TestCase):
    def test_login_grava_cookie_httponly(self):
        r = client.post("/api/session", json={"token": TOKEN})
        self.assertEqual(r.status_code, 204)
        header = r.headers["set-cookie"].lower()
        for part in ("factory_session=", "httponly", "samesite=strict", "path=/", f"max-age={SESSION_TTL_SECONDS}"):
            self.assertIn(part, header)
        self.assertNotIn(TOKEN.lower(), header)

    def test_login_token_errado_401(self): ...          # {"token": "x"*32} -> 401, sem Set-Cookie
    def test_login_corpo_invalido_400_sem_eco(self):    # Review Focus 1
        for body in (b"nao-json", b"[]", b"{}", b'{"token": 1}'):
            r = client.post("/api/session", content=body, headers={"content-type": "application/json"})
            self.assertEqual(r.status_code, 400); self.assertNotIn(TOKEN, r.text)
    def test_get_session(self):   # 401 sem nada; 204 depois do login (cookie no client)
    def test_logout_apaga_cookie(self):  # DELETE -> 204, set-cookie com max-age=0; depois GET /api/session -> 401
    def test_cookie_expira(self):        # login, avança self.now em SESSION_TTL_SECONDS -> GET /api/x 401

class AuthDependencyTest(unittest.TestCase):
    def test_bearer_ok(self):            # GET e POST /api/x com Bearer, sem X-Factory-UI -> 200
    def test_sem_credencial_401(self):   # 401 e headers["www-authenticate"] == "Bearer"
    def test_cookie_get_ok(self):        # depois do login, GET /api/x -> 200
    def test_cookie_post_exige_csrf(self):
        # depois do login: POST /api/x -> 403; com {"X-Factory-UI": "1"} -> 200
    def test_bearer_errado_com_cookie_valido_ok(self):  # vale qualquer uma das duas credenciais válidas
```

Escreva os corpos marcados com `...`/comentário com as asserções do comentário. Os `TestClient` guardam cookies entre chamadas. Para o cookie, use `base_url="http://localhost"`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_http_auth`
Expected: FAIL / ImportError (`make_session_cookie` não existe)

- [ ] **Step 3: Implementar em `src/software_factory/http_auth.py`**

Atualize a docstring do módulo: autenticação comum do app privado (Bearer ou cookie de sessão). `valid_session_cookie` separa o valor no **primeiro** `.`, exige `exp` só com dígitos (`str.isdigit()`, o que rejeita `1e9`), `exp > now` e `hmac.compare_digest` do hexdigest recalculado. Qualquer exceção de parse vira `False`. `auth_dependency`: Bearer válido libera. Senão, cookie válido libera, exceto em método fora de `{"GET", "HEAD", "OPTIONS"}` sem `request.headers.get(CSRF_HEADER) == "1"`, que devolve `HTTPException(403, "cabeçalho X-Factory-UI ausente")`. Sem nenhuma credencial válida: `HTTPException(401, "token inválido", headers={"WWW-Authenticate": "Bearer"})`. O login chama `Response(status_code=204)` + `response.set_cookie(SESSION_COOKIE, make_session_cookie(token, clock()), max_age=SESSION_TTL_SECONDS, httponly=True, samesite="strict", path="/")`. O logout usa `response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")`.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_http_auth`
Expected: OK

(Os módulos que importam `bearer_dependency` quebram até a Task 2. Não rode a suíte completa ainda.)

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/http_auth.py tests/test_http_auth.py
git commit -m "feat: sessão por cookie HMAC e dependência única de autenticação (PER-30)"
```

---

### Task 2: App público × app privado

**Files:**
- Modify: `src/software_factory/api.py`
- Modify: `src/software_factory/providers/http_api.py:21,225`, `src/software_factory/ui/http_api.py:22,130`, `src/software_factory/ui/projects_api.py:15,53`, `src/software_factory/ui/usage_http.py:13,65` (troca `bearer_dependency` por `auth_dependency`, sem mudar a assinatura dos `build_*_router(token, ...)`)
- Modify (testes que montam rotas `/api`): `tests/test_ui_api.py`, `tests/test_providers_api.py`, `tests/test_providers_signin_api.py`, `tests/test_ui_projects_api.py`, `tests/test_ui_usage_api.py`
- Test: `tests/test_api_startup.py`, `tests/test_webhook.py`

**Interfaces:**
- Consumes: `auth_dependency`, `build_session_router` (Task 1).
- Produces (em `software_factory.api`):
  - `create_app(settings: Settings | None = None, temporal_client: Any = None, webhook_store: WebhookStore | None = None) -> FastAPI`: **app público**, só `linear_router`, `GET /health` e o lifespan atual (conecta o Temporal se `app.state.temporal is None` + `start_reconcile`). Os parâmetros `providers_backend` e `ui_backend` saem daqui.
  - `create_private_app(settings: Settings, temporal_client: Any = None, providers_backend: ProvidersBackend | None = None, webhook_store: WebhookStore | None = None, ui_backend: UiBackend | None = None) -> FastAPI`: **app privado**. Com `settings.api_token is None`, levanta `ValueError("FACTORY_API_TOKEN ausente: API privada desligada")`. Monta `build_session_router`, o router de provedores (com `ProvidersBackend.from_settings` se não vier, o que mantém a falha na subida para `CODEX_AUTH_FILE` inválido), o da UI, o de projects e o de usage. O lifespan só conecta o Temporal se `app.state.temporal is None`, **sem** reconciliação. `app.state.settings`, `.temporal` e `.webhook_store` ficam definidos. Título `"software-factory (privado)"`. Sem `/health` próprio.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/test_api_startup.py`, acrescente:

```python
class TestAppSplit(unittest.TestCase):
    def test_publico_nao_serve_api(self):  # critério 1 e contrato da PER-53
        settings = Settings(linear_webhook_secret="s", api_token="t" * 32, token_usage_db=<tmp>)
        client = TestClient(create_app(settings, temporal_client=FakeTemporalClient()))
        for method, path in (("GET", "/api/header"), ("GET", "/api/providers"), ("POST", "/api/session"),
                             ("GET", "/api/projects"), ("GET", "/api/usage")):
            self.assertEqual(client.request(method, path, headers=AUTH).status_code, 404)

    def test_privado_exige_token(self):
        with self.assertRaises(ValueError):
            create_private_app(Settings(linear_webhook_secret="s"))

    def test_privado_nao_inicia_reconciliacao(self):
        temporal = FakeTemporalClient()
        with TestClient(create_private_app(settings_com_token, temporal_client=temporal)):
            pass
        self.assertEqual(temporal.started, [])

    def test_privado_nao_serve_webhook(self):  # POST /webhooks/linear -> 404 no app privado
```

Em `tests/test_webhook.py`, acrescente o teste do critério 4:

```python
    def test_webhook_sem_autenticacao_com_token_configurado(self):
        settings = Settings(linear_webhook_secret=SECRET, token_usage_db=self.db, api_token="t" * 32)
        client = TestClient(create_app(settings, temporal_client=self.temporal))
        payload = issue_payload(labels=[FEATURE], state=BACKLOG, webhook_timestamp=now_ms())
        # post assinado como os outros testes da classe, sem Authorization
        self.assertEqual(<post>(client, json.dumps(payload).encode()).status_code, 200)
        self.assertEqual(client.get("/health").status_code, 200)
```

(Ajuste o helper `self.post` da classe para aceitar um `client`, se ele usar `self.client` fixo.)

Em `tests/test_providers_api.py`, acrescente o Review Focus 4:

```python
    def test_put_por_cookie_exige_x_factory_ui(self):
        client = self.client()
        self.assertEqual(client.post("/api/session", json={"token": TOKEN}).status_code, 204)
        self.assertEqual(client.get("/api/providers").status_code, 200)
        # um PUT que hoje devolve 200 com AUTH (o mesmo de set_secret), mas sem AUTH:
        self.assertEqual(<put sem header>.status_code, 403)
        self.assertEqual(<put com {"X-Factory-UI": "1"}>.status_code, 200)
```

Nos cinco módulos de teste de `/api`, troque `create_app(` por `create_private_app(` nos helpers `client()`. Os testes "sem token as rotas não existem" (ex.: `tests/test_ui_api.py:92`, `token=None`) passam a afirmar que `create_app` (público) devolve 404 para a rota, ou são apagados se `TestAppSplit` já cobrir o caso. Não deixe `create_private_app` ser chamado com `token=None` nesses helpers.

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_api_startup tests.test_webhook tests.test_providers_api`
Expected: FAIL (`create_private_app` não existe)

- [ ] **Step 3: Implementar**

Divida `create_app` em `api.py` conforme o bloco Interfaces e troque `bearer_dependency` por `auth_dependency` nos quatro routers. Atualize as docstrings que dizem "Bearer" para "Bearer ou cookie de sessão (`http_auth.auth_dependency`)".

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_http_auth tests.test_api_startup tests.test_webhook tests.test_providers_api tests.test_providers_signin_api tests.test_ui_api tests.test_ui_projects_api tests.test_ui_usage_api`
Expected: OK

Run: `grep -rn bearer_dependency src tests`
Expected: nenhuma linha

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/api.py src/software_factory/providers/http_api.py src/software_factory/ui/ tests/
git commit -m "feat: separa app público (webhook) do app privado (/api) (PER-30)"
```

---

### Task 3: Dois servidores num processo, compose e docs

**Files:**
- Modify: `src/software_factory/config.py` (`Settings`)
- Modify: `src/software_factory/__main__.py`
- Modify: `docker-compose.yml` (serviço `api`; o `tunnel` continua `api:8000`)
- Modify: `README.md`, `CLAUDE.md`, `docs/architecture.md`
- Test: `tests/test_config.py`, `tests/test_main.py` (novo)

**Interfaces:**
- Consumes: `create_app`, `create_private_app` (Task 2).
- Produces:
  - `Settings.ui_host: str = "127.0.0.1"`, `Settings.ui_port: int = 8001`, lidos de `UI_HOST`/`UI_PORT` em `from_env`. Em `__post_init__`, `ui_port == port` levanta `RuntimeError("UI_PORT igual a PORT: a API privada precisa de outra porta")`.
  - Em `software_factory.__main__`: `async def run_servers(servers: Sequence[Any]) -> None`, que roda `serve()` de cada servidor no mesmo loop. Quando um deles fica com `should_exit = True` (o uvicorn faz isso no sinal, e só o último servidor a instalar o handler recebe o sinal) ou o `serve()` dele termina ou levanta exceção, marca `should_exit = True` em todos, espera todos terminarem e propaga a primeira exceção. Também `async def serve(settings: Settings) -> None`, que conecta o Temporal uma vez (`Client.connect(settings.temporal_address)`), monta o público em `settings.host:settings.port`, o privado em `settings.ui_host:settings.ui_port` (se `settings.api_token`; senão loga `"FACTORY_API_TOKEN ausente: API privada desligada"` e sobe só o público) e chama `run_servers`. `main()` passa a ser `asyncio.run(serve(settings))`.

- [ ] **Step 1: Escrever os testes que falham**

`tests/test_config.py`:

```python
    def test_ui_port_default_e_env(self):   # sem env: ("127.0.0.1", 8001); UI_HOST=0.0.0.0 UI_PORT=9001 -> lidos
    def test_ui_port_igual_a_port_falha(self):
        with self.assertRaises(RuntimeError):
            Settings(linear_webhook_secret="s", port=8000, ui_port=8000)
```

`tests/test_main.py` (Review Focus 5), com um servidor falso:

```python
class FakeServer:
    def __init__(self, fail=False): self.should_exit = False; self.fail = fail; self.stopped = False
    async def serve(self):
        if self.fail: raise OSError("porta ocupada")
        while not self.should_exit: await asyncio.sleep(0.01)
        self.stopped = True

class RunServersTest(unittest.IsolatedAsyncioTestCase):
    async def test_sinal_em_um_para_os_dois(self):
        a, b = FakeServer(), FakeServer()
        task = asyncio.create_task(run_servers([a, b]))
        await asyncio.sleep(0.05); b.should_exit = True
        await asyncio.wait_for(task, 1)
        self.assertTrue(a.stopped and b.stopped)

    async def test_falha_de_um_para_o_outro_e_propaga(self):
        a = FakeServer()
        with self.assertRaises(OSError):
            await asyncio.wait_for(run_servers([a, FakeServer(fail=True)]), 1)
        self.assertTrue(a.stopped)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_config tests.test_main`
Expected: FAIL (`ui_port` / `run_servers` não existem)

- [ ] **Step 3: Implementar `Settings` e `__main__`**

Servidores reais: `uvicorn.Server(uvicorn.Config(app, host=..., port=...))`. Consulte o Context7 (uvicorn) sobre `Server.serve()` e a captura de sinais na versão instalada antes de escrever `serve()`. O `run_servers` acima é o que garante que os dois param, seja qual for o servidor que recebe o sinal.

- [ ] **Step 4: Rodar e ver passar**

Run: `PYTHONPATH=src python3 -m unittest tests.test_config tests.test_main`
Expected: OK

- [ ] **Step 5: Compose**

No serviço `api` de `docker-compose.yml`, acrescente `UI_HOST: 0.0.0.0` e `UI_PORT: "8001"` em `environment` (dentro do container precisa ser `0.0.0.0`) e a porta `"127.0.0.1:${UI_PORT:-8001}:8001"` em `ports`, com um comentário: só o host local alcança. O `tunnel` continua em `api:8000` e não encaminha a 8001. O healthcheck continua no `/health` da 8000.

Run: `docker compose config --quiet && docker compose config | grep -n "8001\|api:8000"`
Expected: sem erro; a 8001 ligada em `127.0.0.1`; o túnel em `api:8000`.

- [ ] **Step 6: Smoke test local**

Rode `FACTORY_API_TOKEN=$(python -c "import secrets;print(secrets.token_urlsafe(32))") LINEAR_WEBHOOK_SECRET=s software-factory` com o Temporal local de pé. Depois verifique: `curl -s localhost:8000/health` devolve `{"status":"ok"}`; `curl -si localhost:8000/api/header` devolve 404; `curl -si localhost:8001/api/header` devolve 401; com `-H "Authorization: Bearer $FACTORY_API_TOKEN"`, 200. Ctrl+C encerra o processo (as duas portas liberadas). Se o Temporal não estiver disponível, registre que o smoke foi pulado.

- [ ] **Step 7: Docs**

- `README.md`: na tabela de variáveis, `UI_HOST`/`UI_PORT` e a linha de `FACTORY_API_TOKEN` (liga o app privado na `UI_PORT`; sem ela, a 8001 não sobe). Na seção "API REST" de provedores, os exemplos `curl` passam a usar `localhost:8001`. Troque o parágrafo da linha 474 ("Com o túnel ngrok ligado, essas rotas ficam públicas...") pela explicação de que o túnel só encaminha a 8000. Nova subseção "Login da UI": `POST /api/session` `{"token": ...}` grava o cookie `factory_session` (httpOnly, SameSite=Strict, 30 dias, sem `Secure` porque é HTTP local); `GET` e `DELETE /api/session`; o cabeçalho `X-Factory-UI: 1` nas ações por cookie; trocar o token derruba as sessões. Na seção do compose, a porta 8001 só em `127.0.0.1`. Na linha 734, `software-factory` sobe as duas portas.
- `CLAUDE.md`: troque a linha "API de provedores em `/api/providers`..." por: "Dois apps no processo `software-factory`: o público (`api.create_app`, `PORT`, túnel) só com `/webhooks/linear` e `/health`; o privado (`api.create_private_app`, `UI_PORT`, só local) com todo `/api/*`, ligado por `FACTORY_API_TOKEN`. Rota nova de UI/API vai no app privado, com `Depends(http_auth.auth_dependency(token))` (Bearer ou cookie `factory_session`; ação por cookie exige `X-Factory-UI: 1`); nunca devolve segredo e nunca renova o auth.json do Codex."
- `docs/architecture.md`: árvore de `src/` (`api.py` com os dois apps, `http_auth.py` com sessão e `auth_dependency`) e as seções das linhas ~608 e ~862 (Bearer só → Bearer ou cookie, app privado). Inclua o contrato da PER-53 (o bloco "Contrato para a PER-53" deste plano, resumido). Não muda workflow nem activity, então não há restrição de deploy.

- [ ] **Step 8: Suíte completa**

Run: `PYTHONPATH=src python3 -m tests.parallel`
Expected: tudo OK

- [ ] **Step 9: Commit**

```bash
git add src/software_factory/config.py src/software_factory/__main__.py tests/test_config.py tests/test_main.py docker-compose.yml README.md CLAUDE.md docs/architecture.md
git commit -m "feat: sobe a API privada em outra porta, fora do túnel (PER-30)"
```
