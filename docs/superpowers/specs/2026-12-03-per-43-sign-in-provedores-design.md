# PER-43 — Sign-in dos provedores pela API (OAuth do Claude, device code do Codex)

## Intenção

Ser a base de backend das telas *Settings / AI providers* do Figma (página "v2 — UX review",
frames `v2 · Claude — *`, `v2 · Codex — *` e `v2 · Providers — expired session`). Com ela, a conta
de cada provedor se conecta pela tela, sem terminal. O front vem depois e só consome a API.

Hoje a credencial `account` só entra colada: o token do `claude setup-token` ou o `auth.json` do
`codex login`. No Codex isso tem um problema extra: o `auth.json` copiado do notebook divide o
refresh token de uso único com o login local (`docs/codex-cli-spike.md`). Com o device code, a
fábrica tem uma sessão só dela.

## Objetivos

- **Claude:** fluxo OAuth com PKCE. A API devolve a URL de sign-in, o usuário cola o código que a
  Anthropic mostra, a API troca o código por um token de **longa duração** (como o
  `setup-token`, ~1 ano, sem refresh) e grava a credencial `account`.
- **Codex:** device code. A API devolve o `user_code`, a URL de verificação e a expiração. O front
  consulta o estado até a aprovação, e a API então monta o `auth.json` e grava a credencial
  `account`.
- **Estados das telas:** aguardando aprovação, código expirado, acesso negado, código inválido,
  conectado.
- **Expiração da credencial:** gravar `expires_at` quando o provedor informa e expor na API
  ("Token expires …", "Your Claude sign-in expired on …"). `expires_at` no passado = status
  `expired`, sem precisar de teste.
- **Conta e plano logo após conectar:** ao gravar a credencial pelo sign-in, rodar o teste de
  conexão, que já existe, para a tela mostrar "Signed in as … · Max plan".

## Fora do escopo

- O front.
- Renovar o token do Claude: o token é de longa duração e o worker só repassa
  `CLAUDE_CODE_OAUTH_TOKEN`.
- Persistir o fluxo pendente: um restart da API no meio do sign-in obriga a começar de novo.
- Mudanças no worker ou nos workflows.

## Anti-objetivos

- Devolver ou registrar em log segredo (verifier, código colado, tokens) em qualquer resposta,
  erro ou log.
- A API renovar o `auth.json` do Codex (a regra da PER-42 continua): o sign-in grava um
  `auth.json` novo, e quem renova é o worker.
- Sobrescrever uma credencial que vem do env.

## Restrições

- Os dois fluxos usam client IDs e endpoints **não documentados** das CLIs (como `codex_auth.py`
  já faz no refresh). Cada constante cita a origem (repo e tag ou versão da CLI).
- `httpx` puro, sem SDK. A API roda num único processo uvicorn (`__main__.py`).
- Credencial de provedor definida no env → sign-in recusado com 409 (`EnvManagedCredential`).
- Sem `FACTORY_CREDENTIALS_KEY` → 503, como no `PUT /credential`.
- Deploy: não muda workflow nem activity.

## Abordagens

- **A. Estado em memória na API, com o polling puxado pelo front (escolhida).** Os fluxos
  pendentes ficam num dicionário do processo, com TTL. Cada `GET` do front faz no máximo uma
  chamada ao provedor. Não tem tarefa em background nem tabela nova. Perder o fluxo num restart
  é aceitável (dura no máximo ~15 min).
- **B. Fluxo pendente no SQLite.** Sobrevive a restart, mas grava verifier e `device_auth_id` em
  disco para um fluxo de minutos. Descartada.
- **C. Um workflow do Temporal por sign-in.** É durável, mas a API passaria a depender do Temporal
  para algo interativo, o que a PER-42 já evitou no teste de conexão. Descartada.

O usuário escolheu A e o token de longa duração no Claude.

## Desenho

### API (sob `/api/providers`, mesmo Bearer)

| Rota | O que faz |
|------|-----------|
| `POST /{provider}/signin` | Abre um fluxo (substitui um pendente do mesmo provedor). Claude: `{signin_id, method: "oauth_code", url, expires_at}`. Codex: `{signin_id, method: "device_code", url, user_code, interval, expires_at}`. |
| `GET /{provider}/signin/{signin_id}` | Estado: `pending`, `connected`, `expired`, `denied`, `failed` (+ `message`). No Codex, se ainda pendente e passado o `interval`, faz uma consulta ao endpoint de token do device. Com `connected`, devolve também a view do provedor (igual ao `GET`). |
| `POST /{provider}/signin/{signin_id}/code` | Só Claude: `{code}` colado (`code#state`). Troca o código e grava. `400`/`invalid_code` se a Anthropic recusar (o fluxo continua pendente para nova tentativa); `expired` depois do TTL. |
| `DELETE /{provider}/signin/{signin_id}` | Cancela (botão Cancel). 204. |

- `signin_id` é aleatório (`secrets.token_urlsafe`). Id desconhecido ou de outro provedor → 404.
- Corpos validados à mão, como em `http_api.py`: o 422 padrão do FastAPI ecoaria o código colado.
- "Colar token" e "trocar método" continuam usando o `PUT|DELETE /{provider}/credential`, que já
  existem.

### Claude (OAuth com PKCE, código colado)

- `start`: gera `code_verifier`, `code_challenge` (S256) e `state`; monta a URL de autorização do
  Claude Code (`claude.ai/oauth/authorize`, `code=true`, redirect para a página que mostra o
  código). Escopos: `user:inference`, mais `user:profile` se o spike mostrar que o token de longa
  duração aceita (senão a conta e o plano continuam vindo do fallback do teste de conexão, sem
  e-mail).
- `code`: separa `code#state`, confere o `state`, faz `POST` no endpoint de token com
  `grant_type=authorization_code`, `code_verifier` e o `expires_in` de longa duração, como o
  `setup-token` faz. Grava `access_token` como credencial `claude`/`account` com
  `expires_at = now + expires_in`.
- TTL do fluxo pendente: 10 min (a confirmar no spike).

### Codex (device code)

- `start`: `POST` em `auth.openai.com/api/accounts/deviceauth/usercode` com o `CLIENT_ID` de
  `codex_auth.py` → `device_auth_id`, `user_code` e `interval`. A URL é
  `auth.openai.com/codex/device`. Expira em 15 min.
- `GET` pendente: `POST .../deviceauth/token` (`device_auth_id`, `user_code`). "Ainda pendente"
  mantém `pending`; recusa → `denied`; passou do prazo → `expired`. Aprovado → troca o
  `authorization_code` em `/oauth/token` (com o `code_verifier` que o servidor devolve) e monta o
  `auth.json` no formato do `codex login` (`tokens.{id_token, access_token, refresh_token,
  account_id}`, `last_refresh`). Valida com `validate_codex_account` e grava como `codex`/`account`.
- Endpoints e formato conforme `codex-rs/login` (device code), na mesma tag do `codex_auth.py`; a
  confirmar no spike.

### Credencial: `expires_at`

- Coluna nova `expires_at TEXT NULL` em `provider_credentials` (`ALTER TABLE` em banco antigo).
  `set_credential` aceita `expires_at` opcional. Colar o token ou o `auth.json` grava `NULL`
  (desconhecido).
- `provider_view`: `expires_at` no passado → `expired`, antes de olhar o teste. A view expõe
  `expires_at` (null para o Codex `account`, que "refreshes automatically", e para credencial
  sem data).

### Depois de gravar

- O sign-in que termina em `connected` roda `test_connection` e grava em `provider_tests`, para a
  view já trazer conta e plano. Se o teste falhar, o sign-in continua `connected` e a view mostra
  o status do teste.

### Onde fica

- `providers/signin.py`: `ClaudeSignIn` e `CodexDeviceSignIn` (só `httpx`, testáveis com
  `MockTransport`) e `PendingSignIns` (dicionário com TTL e um fluxo por provedor, limpeza
  preguiçosa a cada acesso, `asyncio.Lock`).
- `http_api.py`: rotas novas; `ProvidersBackend` ganha `signins: PendingSignIns`.
- `config_store.py`, `registry.py`, `status.py`: `expires_at`.
- `docs/architecture.md` e `README.md`: rotas, fluxos e a origem das constantes.

## Spike antes de implementar (Task 1 do plano)

Com contas reais, conferir:

1. URL de autorização, endpoint de token, `expires_in` aceito e escopos do Claude; se
   `user:profile` funciona junto do token de longa duração.
2. Endpoints e respostas do device code do Codex (pendente, negado, expirado, aprovado) e o
   `auth.json` resultante rodando uma sessão real no worker.
3. Aproveitar para fechar a Task 1 pendente da PER-42 (endpoints de conta e plano).

## Deixado para quem implementa

- Nomes exatos de classes e campos, desde que o contrato da API acima se mantenha.
- Como representar "ainda pendente" vs. "erro" nas respostas do endpoint de device token, conforme
  o spike.
- Formato dos testes (`unittest`, `httpx.MockTransport`, `TestClient` do FastAPI, como nos testes
  da PER-42).
