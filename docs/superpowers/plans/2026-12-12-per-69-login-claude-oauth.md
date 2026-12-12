# PER-69 · Login do Claude (OAuth com código ou token colado) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Sign in with Claude" (card desconectado), "Reconnect"/"Sign in again"/troca para conta (painel Manage e aviso do card) abrem um diálogo que pede a URL de login à API, abre o login do Claude numa nova aba, recebe o código colado e conecta; o mesmo diálogo aceita colar um token de `claude setup-token`.

**Architecture:** Só front, em `frontend/src/pages/settings/`, no molde da PER-68. O hook `useClaudeSignIn` é a máquina de estados (POST → código colado em `POST …/code`, ou token em `PUT /credential` + `POST /test`; `DELETE` ao cancelar). `ClaudeSignInDialog` só desenha, reaproveitando `SignInDialog` e `SignInStep` (que ganha duas props opcionais). A `SettingsPage` passa `onSignIn` também ao card do Claude e recarrega a lista ao conectar. Nenhuma mudança no back: as rotas já existem (PER-43).

**Tech Stack:** React 19 + TypeScript, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** https://linear.app/joao-vitor-zanardo/issue/PER-69 (épica PER-11). Não há spec em arquivo: as decisões estão abaixo. Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`, seção "Claude — login" no frame `259:4358`; diálogos `117:2535` (inicial), `117:2678` (aberta), `117:2824` (colando/conectando), `117:2971` (token), `117:3117` (inválido), `117:3257` (conectado). Plano irmão: `docs/superpowers/plans/2026-12-11-per-68-login-codex-device-code.md`.

## Contrato da API (já existe, `src/software_factory/providers/http_api.py`)

| Ação | Rota | Resposta |
|--|--|--|
| Começar | `POST /api/providers/claude/signin` | `{signin_id, method: "oauth_code", url, expires_at}`; 409 `env_managed`, 503 `master_key_missing` (sem rede: não há 502 aqui, mas trate como erro genérico) |
| Código colado | `POST /api/providers/claude/signin/{id}/code`, corpo `{code}` | 200 `{state, message, error, provider?}`: `connected` (com `provider`, já testado), `expired` (`error: "expired"`), `failed` (`error`: `env_managed` \| `master_key_missing` \| `invalid_credential`); 400 `{detail: {state: "pending", error: "invalid_code", message}, error: "invalid_code"}`; 404 `signin_not_found` (fluxo substituído ou fora da retenção de 10 min); 422 `invalid_body`; 502 `provider_unavailable` |
| Token colado | `PUT /api/providers/claude/credential`, corpo `{kind: "account", value}` | 200 = `Provider`; 409 `env_managed`, 422 `invalid_body`, 503 `master_key_missing`. Não valida nem testa o token |
| Testar | `POST /api/providers/claude/test` | `TestResult` (`types.ts`): `{ok, auth_error, …}`; 409 sem credencial |
| Apagar credencial | `DELETE /api/providers/claude/credential` | 204 |
| Cancelar | `DELETE /api/providers/claude/signin/{id}` | 204 / 404 |

`message` vem em português e livre: **nunca renderizar**. O `code` esperado é `<código>#<state>` (o que a página do Claude mostra); o back faz `strip()`. O OAuth pede só `user:inference`, então `provider.account_display`/`plan_label` normalmente vêm `null` (PER-73), tanto pelo código quanto pelo token.

## Decisões para revisão

Ninguém acompanhou o planejamento (tasks em paralelo); decidi pelo padrão mais sensato. As marcadas **[revisar]** divergem do Figma ou da issue, ou não têm desenho.

1. **[revisar] Passo 1 concluído junta os frames `117:2678` e `117:2824`:** título "Sign in to Claude" com ✓ verde e o link "Edit" ao lado (do `117:2678`), e embaixo "Sign-in page opened. Return with your code." (do `117:2824`). "Edit" e "Back" fazem a mesma coisa (voltam ao passo 1 com o campo limpo), como diz a issue.
2. **[revisar] Links do passo 2:** "Back" sempre; "Reopen sign-in page" só depois de um erro de código (frames `117:2824`/`117:3117`), não logo ao abrir (frame `117:2678` não tem). A issue fala em "Reopen sign-in page" logo ao abrir; segui os frames.
3. **[revisar] Campos de código e token são `type="password"`** (o frame `117:2824` mostra pontos). O frame `117:3117` mostra o texto em claro ("claude-auth-code"); ignorei, porque o critério de aceite diz que código e token nunca aparecem de volta na tela.
4. **[revisar] Cor dos círculos dos passos** segue o Figma do Claude: passo ativo e passo concluído em `color/status/success`, passo pendente em `color/status/neutral`. No Codex (PER-68) os círculos ficaram neutros; o `SignInStep` ganha a prop opcional `highlight` e o Codex não muda.
5. **[revisar] Rodapé por estado:** inicial = "Cancel" + "Open Claude sign-in ↗" (Primary, link `target=_blank`); passo 2 = "Cancel" + "Connect" (Primary); token = "Back" + "Connect" (Primary, frame `117:2971`, sem "Cancel": o "×" e o Esc cancelam); conectado = só "Done" verde, sem "×" (igual ao Codex).
6. **[revisar] Abertura:** o diálogo abre na hora no layout inicial, com "Open Claude sign-in ↗" desabilitado (um `Button` comum) até o POST responder (o POST é local, sem rede). Se o POST falhar, o diálogo fecha e sai o toast (decisão 9), como no Codex. O link "I already have a token — paste it" já funciona antes do POST responder.
7. **[revisar] "Reopen sign-in page"** abre de novo a mesma URL quando o fluxo ainda vale (`invalid_code`: o PKCE e o `state` continuam válidos, o código é que foi recusado). Quando o fluxo acabou (`expired`, 404, `failed`), "Reopen sign-in page" vira um botão que refaz o POST e volta ao passo 1 com a URL nova (abrir aba exige gesto do usuário, então não dá para abrir depois de um `await`).
8. **[revisar] Token:** "Connect" faz `PUT /credential` e, dando certo, `POST /test` (o spinner fica até o teste voltar). Teste com `auth_error: true` → `DELETE /credential` (melhor esforço) e erro inline "This token was rejected. Run `claude setup-token` to get a new one." no estado de token; teste ok, falho sem `auth_error` ou com erro de rede → conectado (a credencial ficou gravada e o card mostra o resultado do teste). O `signin_id` do OAuth, se havia, é apagado ao conectar pelo token.
9. **Erros:**
   - POST de início: 409 → toast "Claude Code is set by an environment variable." sem Retry; 503 → toast "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server." sem Retry; outro/rede → toast "Couldn't start sign-in" + "Retry" (refaz o POST). 401 é do `AuthNotice`.
   - Código: 400 `invalid_code` → inline `INVALID_CODE` (abaixo), borda do campo em `color/status/danger`, fluxo segue; 200 `expired` ou 404 → inline `INVALID_CODE` e fluxo marcado como encerrado (decisão 7); 200 `failed` → inline pelo `error`: `env_managed` → "Claude Code is set by an environment variable.", `master_key_missing` → texto do 503 acima, outro → "Sign-in failed. Reopen the sign-in page to try again."; 422 → inline `INVALID_CODE`; 502/rede → toast Error "Couldn't connect Claude Code" + "Retry" (reenvia o mesmo código, guardado só na closure do toast), sem erro inline.
   - Token: 409/503 → inline com os textos acima; 422 → inline "Paste a token to connect."; rede/5xx → toast "Couldn't connect Claude Code" + "Retry".
   - `INVALID_CODE` = "This code is invalid or expired. Reopen the sign-in page to get a new one." (texto da issue).
10. **Conectado** (frame `117:3257`): círculo verde com ✓, "Claude Code connected" e `accountLine(provider)`; sem conta exibível (o caso comum, ver contrato), "Your Claude account is ready to use with Claude Code.". A issue cita "Account connected / Credential saved immediately…"; segui o frame renderizado, como a PER-68 fez.
11. **Ao conectar**, `reload()` na hora, com o diálogo aberto; o foco vai para "Done"; "Done"/Esc fecham e o foco vai para o card do Claude (`setFocarCard`). Sem toast de sucesso.
12. **Cancelar** ("Cancel", "×", Esc, e desmontar a página) chama `DELETE …/signin/{id}` sem esperar (404 é normal) e fecha. Esc durante "Connect" em voo também cancela; a resposta que chegar depois é descartada (mas pode já ter gravado a credencial: a lista recarrega no próximo polling).
13. Entrar no modo token não apaga o fluxo OAuth: "Back" no token volta ao passo em que estava, com a URL ainda válida. Campo do token começa vazio a cada entrada.
14. Códigos e tokens são aparados (`trim()`) antes de enviar; "Connect" fica desabilitado com o campo vazio ou só com espaços, e enquanto envia.
15. Componentes novos ficam em `pages/settings/` (só Settings usa). O `Spinner` local do `CodexSignInDialog` passa para `SignInDialog.tsx` (export nomeado) e os dois diálogos o importam.

## Global Constraints

- Textos da UI em inglês, exatamente os do Figma/decisões; comentários, docs e commits em português.
- Commits `<tipo>: <descrição> (PER-69)`, com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Hex só em `styles/tokens.css`; o resto usa `var(--…)`. Nenhum token novo. Tokens da issue: `--color-bg-control` (campo), `--color-status-success` (passo), `--color-status-danger` (inválido), `--font-mono-12-regular` (comando `claude setup-token`).
- Segredo nunca volta: o valor do campo só vai no corpo do `POST …/code`/`PUT /credential`; nunca em texto renderizado, toast, `console.*`, URL, `data-*` ou estado do hook. Nunca renderizar `message`, `error` cru nem `signin_id`.
- Front só fala com `/api/*` via `apiGet`/`apiSend` (`api/client.ts`); `UnauthorizedError` nunca gera toast.
- Espaçamentos: confira cada frame com `get_design_context` do Figma (fileKey e nós acima) antes de fechar o CSS; a memória do projeto pede seguir as telas, não só o kit.
- `cd frontend && npm ci` antes da Task 1 (o worktree não tem `node_modules`). Durante a task rode só o arquivo afetado: `cd frontend && npx vitest run src/pages/settings/<arquivo>`; suíte completa (`npm test`, `npm run typecheck`) só na Task 3.
- Vite, se preciso: porta 5169. Não usar 8001, 5168 nem 5173.

## Review Focus

1. **Código ou token vazando:** depois de colar e conectar (ou errar), o valor não aparece em nenhum nó de texto, `value` de input visível como texto, toast nem `console.*`. Teste na Task 1 (`never puts the code or the token in a toast or the console`) e na Task 2 (`never renders the code or the token`).
2. **Resposta velha:** um `POST …/code` que volta depois de Cancel, de "Back" ou de um novo início não muda o estado nem reabre o diálogo. Teste na Task 1 (`ignores a code response after cancel`).
3. **Clique duplo em "Connect" ou em "Sign in":** um só `POST …/code`/`PUT` e um só `POST /signin` em voo. Teste na Task 1 (`sends one code at a time` e `sends one start POST at a time`).
4. **Fluxo expirado ou perdido:** depois de `expired`/404, "Reopen sign-in page" refaz o POST em vez de abrir a URL morta. Teste na Task 1 (`reopen after expired starts a new flow`) e na Task 2 (`reopen is a link while the flow lives and a button after it ends`).
5. **Token ruim aceito pelo PUT:** o PUT não valida; sem o teste, o diálogo diria "connected" com um token inútil. Teste na Task 1 (`a token rejected by the test is deleted and shows the error`).

---

### Task 1: Hook `useClaudeSignIn`

**Files:**
- Create: `frontend/src/pages/settings/useClaudeSignIn.ts`
- Modify: `frontend/src/pages/settings/signin.ts` (tipos do Claude)
- Test: `frontend/src/pages/settings/useClaudeSignIn.test.tsx` (copie o harness de `useCodexSignIn.test.tsx`: `fetchMock`, `desviar`, `chamadas`, `pendente`, `Wrapper`)

**Interfaces:**
- Consumes: `apiSend`, `ApiError`, `UnauthorizedError` (`api/client.ts`); `useToast`; `Provider`, `TestResult` (`./types`).
- Produces (em `signin.ts`):
  ```ts
  export type OAuthStart = { signin_id: string; method: "oauth_code"; url: string; expires_at: string };
  export type CodeResult = { state: "pending" | "connected" | "expired" | "failed"; message: string | null; error: string | null; provider?: Provider };
  ```
- Produces (em `useClaudeSignIn.ts`):
  ```ts
  export type ClaudeSignInError =
    | "invalid_code"   // fluxo segue: Reopen abre a mesma URL
    | "flow_ended"     // expired, 404, failed genérico: Reopen refaz o POST
    | "env_managed" | "master_key_missing" | "token_rejected" | "token_empty";
  export type ClaudeSignIn =
    | { phase: "closed" }
    | {
        phase: "open";
        mode: "oauth" | "token";
        flow: OAuthStart | null;   // null enquanto o POST voa
        flowEnded: boolean;        // true depois de expired/404/failed
        opened: boolean;           // passo 2 visível
        submitting: boolean;
        error: ClaudeSignInError | null;
      }
    | { phase: "connected"; provider: Provider | null };
  export function useClaudeSignIn(onConnected: () => void): {
    state: ClaudeSignIn;
    start: () => void;               // abre o diálogo e faz o POST; também o "Reopen" com fluxo encerrado
    markOpened: () => void;          // clicou no link: vai ao passo 2
    back: () => void;                // "Edit"/"Back" no OAuth: volta ao passo 1, limpa erro
    useToken: () => void;            // mode "token", erro limpo
    leaveToken: () => void;          // "Back" no token: mode "oauth", erro limpo
    submitCode: (code: string) => void;
    submitToken: (token: string) => void;
    cancel: () => void;              // DELETE do signin (se houver) e fecha
    close: () => void;               // só fecha (connected)
  };
  ```
  Os textos dos erros ficam no diálogo (Task 2), não no hook.

- [ ] **Step 1: Write the failing tests** (nomes e asserções principais; `INICIO = "/api/providers/claude/signin"`, `S1 = ${INICIO}/s1`, `start("s1")` = `{signin_id:"s1", method:"oauth_code", url:"https://claude.com/cai/oauth/authorize?x", expires_at: +10 min}`)
  - `starts open with a null flow and fills it after the POST` → logo após `start()`: `{phase:"open", mode:"oauth", flow:null, opened:false}`; depois: `flow.signin_id === "s1"`.
  - `sends one start POST at a time` → dois `start()` com o POST pendente: `chamadas("POST", INICIO).length === 1`.
  - `start errors: 409, 503 and others close with the right toast` → 409: fecha, toast "Claude Code is set by an environment variable.", sem botão; 503: "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server."; 500: "Couldn't start sign-in" + botão "Retry" que refaz o POST; 401: fecha sem toast.
  - `markOpened goes to step 2 and back returns with no error` → `opened` true; após erro `invalid_code`, `back()` → `opened:false, error:null`.
  - `submitCode posts the trimmed code and connects` → `submitCode("  abc#st  ")`: corpo do `POST ${S1}/code` é `{"code":"abc#st"}`; resposta `{state:"connected", provider}` → `{phase:"connected", provider}` e `onConnected` chamado uma vez.
  - `sends one code at a time` → dois `submitCode` com a resposta pendente: um POST; `submitting` true até voltar.
  - `a 400 invalid_code keeps the flow and flags the error` → `error:"invalid_code"`, `flowEnded:false`, `submitting:false`.
  - `expired, 404 and a generic failed end the flow` → cada um: `error:"flow_ended"`, `flowEnded:true`.
  - `failed with env_managed or master_key_missing maps to those errors` → `error` igual ao código; `flowEnded:true`.
  - `a 502 or network error on the code toasts Retry that resends the same code` → toast "Couldn't connect Claude Code"; `error:null`; clicar "Retry" faz outro `POST ${S1}/code` com o mesmo corpo.
  - `reopen after expired starts a new flow` → depois de `flow_ended`, `start()`: novo `POST ${INICIO}`, estado `{flow: s2, opened:false, flowEnded:false, error:null}`, e `DELETE ${S1}` não é exigido (o POST novo substitui no servidor).
  - `submitToken puts the token, tests and connects` → `PUT /api/providers/claude/credential` com `{"kind":"account","value":"tok"}` (aparado), depois `POST /api/providers/claude/test` (`{ok:true, auth_error:false,…}`) → `{phase:"connected", provider: <view do PUT>}`, `onConnected` uma vez, `DELETE ${S1}` chamado (fluxo OAuth sobrando).
  - `a token rejected by the test is deleted and shows the error` → teste `{ok:false, auth_error:true}`: `DELETE /api/providers/claude/credential` chamado, estado `{mode:"token", error:"token_rejected"}`, `onConnected` não chamado.
  - `a test that fails without auth_error still connects` → `{ok:false, auth_error:false}` e também teste com erro de rede: `phase:"connected"`.
  - `token PUT errors: 409, 503, 422 inline and network toasts Retry` → `error` = `env_managed` / `master_key_missing` / `token_empty`; rede → toast "Couldn't connect Claude Code" + "Retry".
  - `useToken and leaveToken keep the OAuth flow` → `useToken()` então `leaveToken()`: `flow.signin_id === "s1"`, `opened` preservado, nenhum `DELETE`.
  - `ignores a code response after cancel` → `submitCode` pendente, `cancel()`, resolver com `connected`: estado `closed`, `onConnected` não chamado.
  - `cancel deletes the sign-in and closes; close does not delete` → `DELETE ${S1}` uma vez no cancel; nenhum no close.
  - `cancels on unmount` → `unmount()` com fluxo aberto: `DELETE ${S1}`.
  - `never puts the code or the token in a toast or the console` → espie `console.log/info/warn/error`; percorra invalid_code, 502 com toast e token rejeitado com os valores `"SECRET-CODE#st"` e `"SECRET-TOKEN"`: nenhum toast (`screen.queryByText(/SECRET/)`) nem chamada de console contém `SECRET`.

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/pages/settings/useClaudeSignIn.test.tsx`
Expected: FAIL (módulo `./useClaudeSignIn` não existe).

- [ ] **Step 3: Implement `useClaudeSignIn` in `useClaudeSignIn.ts`**

Mesmo esqueleto do `useCodexSignIn`: `geracao` (ref que sobe em start/cancel/close/back/leaveToken e invalida respostas velhas), `postGen` (um POST de início por geração), `ativo` (signin_id a apagar no cancel), `onConnectedRef`, `apagar(id)` melhor esforço, efeito de desmontagem que apaga. Um ref `enviando` barra o segundo `submitCode`/`submitToken`. Sem polling e sem contagem (o Claude espera o código; `expires_at` não aparece na tela). `useToken()` não sobe a geração do POST de início, para o fluxo chegar mesmo no modo token.

- [ ] **Step 4: Run to verify they pass**

Run: `cd frontend && npx vitest run src/pages/settings/useClaudeSignIn.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/settings/signin.ts frontend/src/pages/settings/useClaudeSignIn.ts frontend/src/pages/settings/useClaudeSignIn.test.tsx
git commit -m "feat: hook do login do Claude por código ou token (PER-69)"
```

### Task 2: `ClaudeSignInDialog` com os estados do Figma

**Files:**
- Create: `frontend/src/pages/settings/ClaudeSignInDialog.tsx`, `ClaudeSignInDialog.module.css`, `ClaudeSignInDialog.test.tsx`
- Modify: `frontend/src/pages/settings/SignInStep.tsx` + `.module.css` (props `highlight?: boolean` e `action?: ReactNode`)
- Modify: `frontend/src/pages/settings/SignInDialog.tsx` + `.module.css` (export `Spinner`), `CodexSignInDialog.tsx` + `.module.css` (importa o `Spinner`, remove o local)

**Interfaces:**
- Consumes: `ClaudeSignIn`, `ClaudeSignInError` (Task 1); `SignInDialog`, `Spinner`, `SignInStep`; `Button`, `ExternalLinkButton`; `accountLine` (`./providerTexts`); `icons/claude.svg`.
- Produces:
  ```ts
  type Props = {
    state: Exclude<ClaudeSignIn, { phase: "closed" }>;
    onStart: () => void; onOpened: () => void; onBack: () => void;
    onUseToken: () => void; onLeaveToken: () => void;
    onSubmitCode: (code: string) => void; onSubmitToken: (token: string) => void;
    onCancel: () => void; onDone: () => void;
  };
  export function ClaudeSignInDialog(props: Props): JSX.Element;
  ```
  `SignInStep`: `highlight` pinta o círculo com `--color-status-success`; `action` vai ao lado do título (o "Edit"). Sem as props, o Codex fica igual.

Textos fixos: título "Sign in with Claude"; descrição "Use your Claude subscription to connect Claude Code."; passo 1 "Sign in to Claude" / "A new tab opens. Come back here with the code shown after signing in." (aberto: "Sign-in page opened. Return with your code."); passo 2 "Paste the code" / "Paste the code here to connect your account." (só antes de aberto), campo com `aria-label` e placeholder "Paste authentication code", nota "Your code is used once to securely connect your account."; link "I already have a token — paste it" (só no passo 1 do OAuth); token: passo "Paste a token", placeholder "Paste the token from `claude setup-token`", nota "Run `claude setup-token` in a terminal to get a token." com o comando em mono 12. Erros: decisão 9. O valor dos campos é estado local do diálogo; limpa ao trocar de modo/passo (use `key` no campo).

- [ ] **Step 1: Write the failing tests**
  - `initial: two steps, the token link and Open disabled until the flow arrives` → `flow:null`: botão "Open Claude sign-in" desabilitado; com flow: link com `href === flow.url`, `target="_blank"`, clicar chama `onOpened`.
  - `step 2: Edit and Back call onBack; Connect is disabled when empty or blank` → digite "   ": "Connect" desabilitado; digite "abc#st" + clicar: `onSubmitCode("abc#st")`; Enter no campo também envia.
  - `connecting shows the spinner and disables Connect` → `submitting:true`: "Connect" desabilitado e `aria-busy="true"`.
  - `invalid code shows the text and marks the field` → `error:"invalid_code"`: texto `INVALID_CODE` com `role="alert"`; campo com `aria-invalid="true"`.
  - `reopen is a link while the flow lives and a button after it ends` → `invalid_code`: "Reopen sign-in page" é `<a href={flow.url}>` que chama `onOpened`; `flow_ended`: é `<button>` que chama `onStart`.
  - `failed errors show their own text` → `env_managed`, `master_key_missing`, `flow_ended` com os textos da decisão 9.
  - `token mode: Back calls onLeaveToken and Connect sends the token` → footer "Back" + "Connect"; sem "Cancel"; "×" chama `onCancel`; `token_rejected` mostra "This token was rejected. Run `claude setup-token` to get a new one."
  - `Cancel, Close and Esc call onCancel` → no passo 1 e no 2.
  - `connected: account line or the generic text, Done focused, Esc calls onDone` → com `account_display`: `accountLine`; sem: "Your Claude account is ready to use with Claude Code."; título "Claude Code connected"; sem "Close".
  - `never renders the code or the token` → digite "SECRET-CODE#st", passe por submitting, `invalid_code` e `connected`; e "SECRET-TOKEN" no token: `document.body.textContent` sem `SECRET`; os inputs têm `type="password"`.
  - `SignInStep highlight paints the circle` (em `SignInDialog.test.tsx` ou novo `SignInStep.test.tsx`) → `data-highlight="true"` no círculo; sem a prop, ausente.

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/pages/settings/ClaudeSignInDialog.test.tsx src/pages/settings/SignInDialog.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement** `SignInStep` (props novas), `Spinner` exportado, `ClaudeSignInDialog` e o CSS. Campo: 464 px de largura máx., fundo `--color-bg-control`, borda `--color-border-divider`, borda `--color-status-danger` com erro; "Edit", "Back", "Reopen sign-in page" e o link do token são `Button variant="ghost" size="small"` (confira no Figma). Foco inicial: "Open Claude sign-in" (passo 1), o campo (passo 2 e token, via `initialFocus` só ao montar; ao trocar de passo use um efeito como o do "Done" no Codex), "Done" (conectado).

- [ ] **Step 4: Compare with Figma** — `get_design_context` em `117:2535`, `117:2824`, `117:2971`, `117:3117`, `117:3257`; ajuste gaps, alturas e fontes. Sem tokens novos.

- [ ] **Step 5: Run to verify they pass, plus the Codex dialog**

Run: `cd frontend && npx vitest run src/pages/settings/ClaudeSignInDialog.test.tsx src/pages/settings/SignInDialog.test.tsx src/pages/settings/CodexSignInDialog.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/pages/settings/
git commit -m "feat: diálogo de login do Claude com os estados do Figma (PER-69)"
```

### Task 3: Ligar ao card e à tela, docs e verificação

**Files:**
- Modify: `frontend/src/pages/settings/SettingsPage.tsx` (usa `useClaudeSignIn(reload)`, `onSignIn` despacha por `p.id`, passa `onSignIn` a todos os cards, renderiza `ClaudeSignInDialog`; Done → `close()` + `setFocarCard({ id: "claude" })`)
- Modify: `frontend/src/pages/settings/SettingsPage.test.tsx` (o teste `only the Codex card gets the sign-in` vira `both cards get the sign-in`)
- Modify: `docs/architecture.md` (parágrafo do front, linha 171: troque "que a `SettingsPage` passa só ao card do Codex (o Claude espera a PER-69)" pela descrição do login do Claude: `useClaudeSignIn`, código colado em `POST …/code`, token em `PUT /credential` + `POST /test`, `DELETE` ao cancelar)
- Modify: `README.md` só se ele descrever o login pela UI (confira com `grep -n "Sign in\|sign-in\|setup-token" README.md`)

**Interfaces:**
- Consumes: `useClaudeSignIn` (Task 1), `ClaudeSignInDialog` (Task 2), `useProviders().reload`.

- [ ] **Step 1: Write the failing tests** (em `SettingsPage.test.tsx`, bloco do login)
  - `both cards get the sign-in` → "Sign in with Claude" e "Sign in with ChatGPT" habilitados.
  - `Claude: open, paste the code and connect without reloading the page` → clicar "Sign in with Claude", POST respondido, clicar "Open Claude sign-in", colar e "Connect"; resposta `connected`: "Claude Code connected" visível e um `GET /api/providers` a mais na hora; "Done" fecha e o foco vai ao card do Claude.
  - `Claude: a pasted token connects` → "I already have a token — paste it", colar, "Connect": PUT + POST test, diálogo conectado.
  - `Reconnect in Manage opens the Claude dialog` → card do Claude conectado com `auth_method: "account"`, abrir Manage, "Reconnect": diálogo "Sign in with Claude" aberto.

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/pages/settings/SettingsPage.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement** a ligação na `SettingsPage` e atualize `docs/architecture.md` (e o README, se for o caso).

- [ ] **Step 4: Full verification**

Run: `cd frontend && npm test && npm run build` (o `build` já roda `tsc --noEmit`)
Expected: tudo verde, sem warnings novos de tipo. Depois `PYTHONPATH=src python3 -m tests.parallel` na raiz (nada do back mudou; deve passar igual).

- [ ] **Step 5: Manual check (opcional, se houver servidor local)** — `cd frontend && npx vite --port 5169`: abrir o diálogo, conferir os seis estados contra os frames e que o campo nunca mostra o texto.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/pages/settings/SettingsPage.tsx frontend/src/pages/settings/SettingsPage.test.tsx docs/architecture.md README.md
git commit -m "feat: login do Claude a partir do card e do painel Manage (PER-69)"
```
