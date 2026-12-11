# PER-67 · AI providers (gerenciar conexão) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Preencher o painel "Manage" do card de provedor: método de autenticação, conta ou credencial mascarada, testar a conexão, trocar para API key, reconectar e desconectar, com os estados testando, teste falhou, sessão expirada e credencial do ambiente.

**Architecture:** Só front, em `frontend/src/pages/settings/` (mais uma variante do `Select` base). A API já tem tudo (PER-42, PER-73/PER-78): `GET /api/providers`, `POST /api/providers/{id}/test`, `PUT /api/providers/{id}/credential`, `DELETE …/credential`. O `useProviders` ganha `testConnection` e `saveApiKey`; o card ganha dois componentes novos: `ManagePanel` (conteúdo do painel) e `ConnectionAlert` (aviso de expirada/falha, no pé do card). Os textos de aviso saem de funções puras em `providerTexts.ts`.

**Tech Stack:** React 19 + TypeScript, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova. Nenhuma mudança no back.

**Spec:** https://linear.app/joao-vitor-zanardo/issue/PER-67 (épica PER-11). Não há spec em arquivo: as decisões estão abaixo. Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`, frames `117:910` (Manage do Codex), `117:3387` (testando), `117:1432` (teste falhou, 401), `117:1573` (sessão expirada), `117:1825` (diálogo trocar método, `219:4954`), `117:1182` (API key), `117:1045` (credencial do ambiente). Plano anterior da mesma tela: `docs/superpowers/plans/2026-12-11-per-66-ai-providers-lista.md`.

## Decisões tomadas

Rodando sem o usuário na sessão (fluxo paralelo PER-67/PER-68). As marcadas com **[revisar]** divergem do texto da issue ou do Figma.

1. **[revisar] Figma ganha do texto da issue** quando divergem (memória "seguir o Figma"): expirada usa o Alert do `117:1573` ("Sign-in expired" / "Your Claude sign-in expired on Nov 28, 2026 at 14:28. Sign in again." + "Sign in again"); falha usa o do `117:1432` ("Claude Code rejected the credential (401). Sign in again to reconnect." + "Tested today at 14:28 · 2 min ago" + "Sign in again" e "Retry"); linha de uso da expirada é "Usage unavailable".
2. **[revisar] Os avisos ficam no pé do card, visíveis com o painel fechado ou aberto** (no `117:1573` o painel está fechado e o aviso aparece). É estado persistente: Alert, não toast.
3. **Mapa status → aviso** (a API já manda `status_reason`, `expired_at` e `last_test.{error_code,http_status}`):
   - `expired` + `credential_expired` → attention, texto do item 1, ação "Sign in again".
   - `expired` + `test_rejected` (401/403) → danger, "{label} rejected the credential ({http_status}). Sign in again to reconnect."; com API key, "… Replace the key to reconnect." e ação "Replace key". Mais "Retry".
   - `test_failed` por `error_code`: `network` → "Couldn't reach {label}. Check the network and retry."; `blocked` → "The request to {label} was blocked before reaching the provider (403)."; `provider_error` → "{label} returned an error ({http_status})."; outro → "Connection test failed.". Ação "Retry".
   - `message` do teste nunca aparece (vem livre, em português, e pode citar o provedor).
4. **[revisar] Badge "Error" para `test_rejected`** (como no `117:1432`); `credential_expired` continua "Sign-in expired".
5. **Reconnect, "Sign in again" e a opção "Account (subscription)" chamam `onSignIn(p)`**, prop opcional do card. Sem ela, ficam desabilitados. Esta task não passa `onSignIn`: quem liga é a PER-68 (Codex) e a PER-69 (Claude). O botão de login do card desconectado também passa a usar `onSignIn` (`disabled={!onSignIn}`), para a PER-68 só ter de passar a prop. **Não implementar o diálogo de login.**
6. **Trocar para API key:** escolher "API key" no select abre o `ConfirmDialog` "Switch to API key?" (`219:4954`). Confirmar só abre o modo de edição da chave (campo vazio, "Save key" e "Cancel"); nada muda no servidor até salvar. "Replace key" (quando já é API key) abre o mesmo modo sem diálogo. Escolher "Account (subscription)" estando em API key chama `onSignIn` direto, sem diálogo (o login só troca a credencial se terminar).
7. **Salvar a chave:** `PUT /credential {kind: "api_key", value}` → toast "API key saved" → `POST /test` (estado testando). Falha do teste aparece pelo Alert do item 3. Erros do PUT ficam inline sob o campo (o campo continua aberto, com o que foi digitado): 422 "Enter a valid API key."; 409 "This credential is managed by the environment."; 503 "The server can't store credentials: FACTORY_CREDENTIALS_KEY isn't set."; outro "Couldn't save the key. Try again.". O valor digitado sai do estado assim que o PUT responde 200 e nunca vai para log, toast ou URL.
8. **Testar:** "Test connection" e "Retry" chamam `POST /test`. Durante o teste: botão "Testing…" com spinner, desabilitado; select, Reconnect/Replace key, Disconnect e "Manage" desabilitados; a última linha do card vira "Testing connection…". Sucesso: toast saved "{label} connection works" + recarrega. `ok: false`: sem toast, recarrega (o Alert aparece). 409 `no_credential` → toast error "Connect {label} before testing."; 409 `master_key_missing`/`undecryptable` → toast error com o texto `UNREADABLE` que o card já tem; outro erro → toast error "Couldn't test {label}" com "Retry". 401: silencioso (o `AuthNotice` cuida).
9. **[revisar] Credencial do ambiente segue o `117:1045`:** método numa caixa estática ("Account (subscription) · Environment" ou "API key · Environment"), "Credential" com a máscara e "Read only" à direita, linha ⓘ "Set by environment variable {env_var}. Remove it from .env to manage it here." (em vez do Alert info que a PER-66 pôs), "Test connection" habilitado, Reconnect e Disconnect desabilitados e a nota "Reconnect and disconnect are unavailable while this credential is managed by the environment.". Sem `env_var`: "Set by an environment variable. Remove it from .env to manage it here.".
10. **Máscara:** mostra `mask` da API como vem (`••••a9F3`; Codex por conta vem `auth.json` e não aparece, porque o método é conta). Não imitar o prefixo `sk-ant-` do mock (pendência registrada na PER-73).
11. **Conector:** o texto continua vindo da API (`connector.title`). O "rate limit or errors" do `117:1182` é falso (failover só por limite; PER-73).
12. **[revisar] Select:** o `Select` base ganha a variante `field` (rótulo acima, caixa com a largura do container, ✓ na opção escolhida, `disabled` e opção desabilitada), em vez de um combobox novo só para esta tela. A variante `filter` (padrão) não muda.
13. **Notas do método:** conta → "Uses your subscription. Credential actions apply immediately."; API key → "Your key is stored securely. Credential updates apply immediately.".
14. **Linha "Account" do painel:** `Signed in as {account_display} · {plan_label}` (mesma regra de `accountLine`); sem `account_display`, "Account connected".

## Global Constraints

- Textos da UI em inglês; comentários, docs e commits em português.
- Commits `<tipo>: <descrição> (PER-67)`, com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Hex só em `styles/tokens.css`; o resto usa `var(--…)`. Tokens citados na issue: `--color-bg-control` (select e campo), `--color-status-danger` (Disconnect e falha), `--color-status-attention` (expirada), `--color-text-muted` (máscara).
- No front, só mudam `pages/settings/`, `components/Select.tsx` (+ `.module.css`, `.test.tsx`) e `docs/architecture.md`.
- Nenhum segredo na tela: só `mask`, `account_display`, `plan_label` e `env_var` (nome). Nunca renderizar `account`, `plan` cru, `error` nem `last_test.message`. A chave digitada só vive no `<input type="password" autoComplete="off">` e no corpo do PUT.
- Escopo da PER-68 (diálogo de login do Codex) e da PER-69 (login do Claude) fica fora; a PER-68 roda em paralelo e também mexe em `ProviderCard.tsx`: manter as mudanças lá pequenas e o conteúdo novo em arquivos novos.
- Testes do front usam `TZ=UTC` (já em `vite.config.ts`). Rodar um arquivo: `cd frontend && npx vitest run src/pages/settings/<arquivo>`.
- Worktree `/home/joaov/projects/sf-wt/per-67`; `cd frontend && npm ci` antes da Task 1 (não há `node_modules`). Vite, se preciso: porta 5167 (a 5166 pode estar com a PER-68).

## Review Focus

1. Chave digitada vaza: depois de salvar (ou de erro 422), o valor não aparece em toast, Alert, nem no DOM fora do `<input>` → Task 3 `never puts the typed key in a toast` e Task 5 `clears the field after saving`.
2. Polling chega no meio do teste: o estado testando não some e o botão não reabilita antes da resposta → Task 3 `keeps testing while a poll lands`.
3. Provedor recém-testado com `http_status: null` ou `expired_at: null`: sem "(null)", "Invalid Date" ou "NaN" → Task 1 `omits what the API does not know`.
4. Credencial do ambiente com o painel aberto: Disconnect e Reconnect desabilitados mesmo se `onSignIn` existir; Test connection funciona → Task 5 `env credential is read only`.
5. Cancelar o diálogo "Switch to API key?": o select volta ao método atual e nada é enviado → Task 5 `cancel keeps the method`.

## Mapa de arquivos

| Arquivo | Papel |
|---|---|
| `frontend/src/pages/settings/types.ts`, `fixtures.ts` | campos novos da view e resultado do teste |
| `…/providerTexts.ts` | `usageLine` expirada, `testedLine`, `connectionAlert`, `methodLabel` |
| `frontend/src/components/Select.tsx` + `.module.css` | variante `field` |
| `…/useProviders.ts` | `testConnection`, `saveApiKey`, `testing` |
| `…/ConnectionAlert.tsx` | Alert de expirada/falha no pé do card |
| `…/ManagePanel.tsx` + `.module.css` | conteúdo do painel Manage |
| `…/ProviderCard.tsx` + `.module.css` | liga painel, aviso, testando e `onSignIn` |
| `…/SettingsPage.tsx` | passa as ações do hook aos cards |
| `docs/architecture.md` | linha da tela `settings` |

---

### Task 1: Tipos e textos derivados

**Files:**
- Modify: `frontend/src/pages/settings/types.ts`, `fixtures.ts`, `providerTexts.ts`
- Test: `frontend/src/pages/settings/providerTexts.test.ts`

**Interfaces:**
- Produces:
  - `Provider` ganha `credential_source: "env" | "store" | null`, `status_reason: "credential_expired" | "test_rejected" | "test_failed" | null`, `expired_at: string | null`, e `last_test: { tested_at: string; ok: boolean; error_code: string | null; http_status: number | null } | null`. (`message` existe na API mas **não** entra no tipo.)
  - `type TestResult = { ok: boolean; auth_error: boolean; error_code: string | null; http_status: number | null; tested_at: string }` (de novo sem `message`, `account`, `plan`).
  - `methodLabel(m: Provider["auth_method"]): string` → `"Account (subscription)"` | `"API key"` | `"Not set"`.
  - `testedLine(testedAt: string, now: Date): string` → `"Tested today at 14:28 · 2 min ago"`; outro dia: `"Tested Nov 28 at 14:28 · 3 d ago"`. Reaproveita o relativo de `ago` (extrair `relative(testedAt, now)` → `"just now" | "2 min ago" | "3 h ago" | "3 d ago"`; `testLine` continua dando `"Last tested 2 min ago"`).
  - `type ConnectionNotice = { tone: "attention" | "danger"; title: string; description: string | null; signIn: boolean; replaceKey: boolean; retry: boolean }`
  - `connectionAlert(p: Provider, now: Date): ConnectionNotice | null` — mapa da decisão 3. `signIn` só em `expired` com `auth_method === "account"`; `replaceKey` só em `test_rejected` com `api_key`.
  - `usageLine(p)` devolve `"Usage unavailable"` quando `status === "expired"`; `usagePercent` devolve `null` nesse caso (a barra some).

- [ ] **Step 1: `npm ci` no `frontend/`.**
- [ ] **Step 2: Atualizar `fixtures.ts`** com os campos novos (`credential_source: "store"`, `status_reason: null`, `expired_at: null`, `last_test: { tested_at: "2026-12-11T11:58:00Z", ok: true, error_code: null, http_status: null }`).
- [ ] **Step 3: Testes que falham** (com `now = new Date("2026-12-11T14:30:00Z")`):

```ts
it("credential expired", () => {
  const p = provider("claude", { status: "expired", status_reason: "credential_expired", expired_at: "2026-11-28T14:28:00Z" });
  expect(connectionAlert(p, now)).toEqual({ tone: "attention", title: "Sign-in expired",
    description: "Your Claude sign-in expired on Nov 28, 2026 at 14:28. Sign in again.", signIn: true, replaceKey: false, retry: false });
});
it("rejected (account)", () => {
  const p = provider("claude", { status: "expired", status_reason: "test_rejected",
    last_test: { tested_at: "2026-12-11T14:28:00Z", ok: false, error_code: "rejected", http_status: 401 } });
  expect(connectionAlert(p, now)).toMatchObject({ tone: "danger",
    title: "Claude Code rejected the credential (401). Sign in again to reconnect.",
    description: "Tested today at 14:28 · 2 min ago", signIn: true, retry: true });
});
it("rejected (api key) asks to replace the key", ...); // title termina em "Replace the key to reconnect.", replaceKey: true, signIn: false
it.each([["network", null, "Couldn't reach Codex. Check the network and retry."],
         ["blocked", 403, "The request to Codex was blocked before reaching the provider (403)."],
         ["provider_error", 500, "Codex returned an error (500)."],
         ["weird", null, "Connection test failed."]])("test failed: %s", ...); // tone danger, retry true
it("no notice when connected or disconnected", ...);
it("omits what the API does not know", () => {
  // test_rejected com http_status null → "Claude Code rejected the credential. Sign in again to reconnect."
  // credential_expired com expired_at null → "Your Claude sign-in expired. Sign in again."
  // nenhum texto contém "null", "NaN" nem "Invalid Date"
});
it("usage unavailable when expired", ...); // usageLine → "Usage unavailable", usagePercent → null
it("testedLine on another day", ...);       // "Tested Nov 28 at 14:28 · 13 d ago"
```

O nome usado em "Your {x} sign-in" é `{ claude: "Claude", codex: "ChatGPT" }`.

- [ ] **Step 4: Rodar e ver falhar:** `npx vitest run src/pages/settings/providerTexts.test.ts` → FAIL (`connectionAlert` não existe).
- [ ] **Step 5: Implementar** em `providerTexts.ts`. Datas com `Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" })` e a `hora()` que já existe.
- [ ] **Step 6: Rodar** `npx vitest run src/pages/settings` e `npm run typecheck` → PASS.
- [ ] **Step 7: Commit** `feat: textos de aviso de conexão do provedor (PER-67)`.

### Task 2: Variante `field` do Select

**Files:**
- Modify: `frontend/src/components/Select.tsx`, `Select.module.css`
- Test: `frontend/src/components/Select.test.tsx`

**Interfaces:**
- Produces: `Select` aceita `variant?: "filter" | "field"` (padrão `"filter"`, comportamento atual intacto), `allLabel?: string` (sem ele não há opção `null`; obrigatório na `filter` por convenção, não por tipo), `disabled?: boolean`, e `SelectOption` ganha `disabled?: boolean`. Na `field`: o rótulo fica acima da caixa (`font-ui-12-medium`, `--color-text-primary`, 8px de gap), caixa com `width: 100%`, 36px de altura, fundo `--color-bg-control`; lista sob a caixa com ✓ (`--color-status-success`) antes da opção escolhida (Figma `117:1182`). Opção desabilitada: `aria-disabled="true"`, não é escolhida por clique, Enter nem setas (as setas pulam ela).

- [ ] **Step 1: Testes que falham:**

```tsx
it("field variant: label above, no all option", ...); // getByRole("combobox", { name: /Authentication method/ }); abrir → 2 options, nenhuma "All"
it("field variant marks the chosen option", ...);     // option "API key" aria-selected=true
it("disabled select does not open", ...);             // combobox disabled; click não abre listbox
it("skips and ignores a disabled option", ...);       // ArrowDown pula; click não chama onChange
it("filter variant unchanged", ...);                  // já coberto pelos testes atuais: devem continuar passando sem edição
```

- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/components/Select.test.tsx`.
- [ ] **Step 3: Implementar.** `data-variant` na raiz; CSS da `field` em seletores `[data-variant="field"]`.
- [ ] **Step 4: Rodar** `npx vitest run src/components` → PASS.
- [ ] **Step 5: Commit** `feat: variante field do Select (PER-67)`.

### Task 3: `testConnection` e `saveApiKey` no `useProviders`

**Files:**
- Modify: `frontend/src/pages/settings/useProviders.ts`
- Test: `frontend/src/pages/settings/useProviders.test.tsx`

**Interfaces:**
- Consumes: `TestResult` (Task 1); `apiSend`, `ApiError`, `UnauthorizedError` de `api/client.ts`; `useToast().show({ kind: "saved" | "error", message, action? })`.
- Produces (no retorno do hook, além do que já existe):
  - `testing: ReadonlySet<ProviderId>` — provedores com teste em voo.
  - `testConnection(p: Pick<Provider, "id" | "label">): Promise<void>` — nunca rejeita. `POST /api/providers/{id}/test`; regras e textos da decisão 8. Ignora chamada se o provedor já está em `testing`. No fim (sucesso ou erro), sai de `testing` e chama `reload()`.
  - `type SaveKeyError = "invalid" | "env_managed" | "no_master_key" | "failed"`
  - `saveApiKey(p: Pick<Provider, "id" | "label">, value: string): Promise<SaveKeyError | null>` — `PUT /api/providers/{id}/credential` com `{ kind: "api_key", value }`; 422 → `"invalid"`, 409 → `"env_managed"`, 503 → `"no_master_key"`, outro (menos 401) → `"failed"`, 401 → `"failed"` sem toast. Sucesso: toast saved "API key saved", depois `void testConnection(p)`, devolve `null`.
  - Ambos funcionam com a tela desmontada sem `setState` (usar o `montado` que já existe).

- [ ] **Step 1: Testes que falham** (mock de `fetch` como nos testes atuais do arquivo):

```tsx
it("test ok shows a toast and reloads", ...);          // POST /api/providers/claude/test; toast "Claude Code connection works"; novo GET
it("test not ok reloads without a toast", ...);
it("marks the provider as testing until the answer", ...); // testing.has("claude") true durante, false depois
it("keeps testing while a poll lands", ...);           // GET do polling resolve no meio: testing continua true
it("409 no_credential", ...);                           // toast "Connect Claude Code before testing.", sem Retry
it("network error offers Retry", ...);                  // toast "Couldn't test Claude Code" + Retry que repete o POST
it("401 is silent", ...);
it("saves the key, then tests", ...);                   // PUT body {kind:"api_key", value:"sk-test-123456789"}; toast "API key saved"; depois POST /test
it.each([[422, "invalid"], [409, "env_managed"], [503, "no_master_key"], [500, "failed"]])("save error %s", ...); // sem POST /test
it("never puts the typed key in a toast", ...);         // em todos os caminhos acima, nenhum toast contém "sk-test-123456789"
```

- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/pages/settings/useProviders.test.tsx`.
- [ ] **Step 3: Implementar.** `testing` como `useState<ReadonlySet<ProviderId>>`, com um ref espelho para o "já está testando". As escritas de credencial não passam pela fila de config (não mexem em `config`).
- [ ] **Step 4: Rodar** `npx vitest run src/pages/settings` → PASS.
- [ ] **Step 5: Commit** `feat: testar conexão e salvar API key no useProviders (PER-67)`.

### Task 4: `ConnectionAlert`

**Files:**
- Create: `frontend/src/pages/settings/ConnectionAlert.tsx`
- Test: `frontend/src/pages/settings/ConnectionAlert.test.tsx`

**Interfaces:**
- Consumes: `connectionAlert` (Task 1), `Alert`, `Button`.
- Produces: `ConnectionAlert({ provider, now, busy, onSignIn, onReplaceKey, onRetry }: { provider: Provider; now: Date; busy: boolean; onSignIn?: () => void; onReplaceKey: () => void; onRetry: () => void })` — renderiza `null` sem aviso. Botões no `action` do Alert: "Sign in again" (Button secondary; `disabled` sem `onSignIn`), "Replace key" (quando `replaceKey`), "Retry" (Button ghost, quando `retry`). `busy` desabilita "Retry" e "Replace key".

- [ ] **Step 1: Testes que falham:** `expired shows Sign in again` (role alert, título, descrição, botão desabilitado sem `onSignIn`, chama `onSignIn` com ele); `rejected shows Retry` (clique chama `onRetry`); `api key rejected shows Replace key`; `nothing when connected`; `busy disables Retry`.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Rodar** `npx vitest run src/pages/settings/ConnectionAlert.test.tsx` → PASS.
- [ ] **Step 5: Commit** `feat: aviso de sessão expirada e de teste que falhou (PER-67)`.

### Task 5: `ManagePanel`

**Files:**
- Create: `frontend/src/pages/settings/ManagePanel.tsx`, `ManagePanel.module.css`
- Test: `frontend/src/pages/settings/ManagePanel.test.tsx`

**Interfaces:**
- Consumes: `Select` `field` (Task 2), `ConfirmDialog`, `Button`, `methodLabel`/`accountLine` (Task 1), `SaveKeyError` (Task 3).
- Produces:
  ```ts
  type ManagePanelProps = {
    provider: Provider;
    testing: boolean;
    editingKey: boolean;                 // controlado pelo card: "Replace key" do Alert também abre
    onEditKey: (open: boolean) => void;
    onTest: () => void;
    onSaveKey: (value: string) => Promise<SaveKeyError | null>;
    onSignIn?: () => void;
    onDisconnect: () => void;
  };
  export function ManagePanel(props: ManagePanelProps): JSX.Element
  ```
- Layout (Figma `117:910`, `117:1182`, `117:1045`): duas colunas — esquerda "Authentication method" (select, ~310px), direita "Account" (texto) ou "API key"/"Credential" (caixa com a máscara, `--color-text-muted`, fundo `--color-bg-control`); nota do método abaixo; linha de botões: "Test connection", "Reconnect" (conta) ou "Replace key" (API key), e "Disconnect" (danger) à direita. Textos das decisões 6, 7, 9, 13 e 14.
- Estado interno: `pedindoTroca` (diálogo aberto), `valor` do campo, `erro: SaveKeyError | null`, `salvando`.
- Modo edição (`editingKey`): à direita, rótulo "API key", `<input type="password" autoComplete="off" placeholder="Paste your API key">`, erro inline (`role="alert"`) com o texto da decisão 7, botões "Save key" (primary, desabilitado com campo vazio ou `salvando`) e "Cancel". O select mostra "API key" enquanto edita. Sucesso: limpa `valor` e chama `onEditKey(false)`.
- Testando (`testing`): "Testing…" com spinner (`<span className={styles.spinner} aria-hidden>`, CSS `@keyframes` com `prefers-reduced-motion: reduce` parando a animação), tudo o mais desabilitado.

- [ ] **Step 1: Testes que falham:**

```tsx
it("account method", ...);           // combobox "Authentication method" com "Account (subscription)"; "Signed in as j•••@gmail.com · Plus plan"; nota de conta; botões Test connection, Reconnect, Disconnect
it("reconnect calls onSignIn and is disabled without it", ...);
it("api key method shows the mask", ...); // provider({auth_method:"api_key", mask:"••••a9F3", account_display:null}) → "••••a9F3", "Replace key", nota de API key
it("switching to API key asks first", ...); // escolher "API key" → dialog "Switch to API key?" com "This signs out j•••@gmail.com. Tasks will use your API key and be billed per token."; confirmar → onEditKey(true)
it("cancel keeps the method", ...);   // Cancel → combobox volta a "Account (subscription)"; onEditKey não chamado
it("choosing Account from API key calls onSignIn", ...); // e a opção fica aria-disabled sem onSignIn
it("saves the key", ...);             // editingKey; digita; Save key → onSaveKey("sk-test-123456789")
it("clears the field after saving", ...); // onSaveKey resolve null → onEditKey(false); o texto não está no DOM
it.each([["invalid","Enter a valid API key."], ["env_managed","This credential is managed by the environment."],
         ["no_master_key","The server can't store credentials: FACTORY_CREDENTIALS_KEY isn't set."], ["failed","Couldn't save the key. Try again."]])("save error %s", ...); // campo continua aberto
it("testing disables everything", ...); // botão "Testing…" disabled; combobox, Reconnect, Disconnect disabled
it("env credential is read only", ...); // managed_by_env, env_var "CLAUDE_CODE_OAUTH_TOKEN", onSignIn presente: sem combobox, texto "Account (subscription) · Environment", "Read only", linha do env_var, Test connection habilitado, Reconnect e Disconnect disabled, nota de indisponível
it("disconnect calls onDisconnect", ...);
```

- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar** `ManagePanel.tsx` e o CSS (só `var(--…)`).
- [ ] **Step 4: Rodar** `npx vitest run src/pages/settings/ManagePanel.test.tsx` → PASS.
- [ ] **Step 5: Commit** `feat: painel Manage com método, credencial e testes (PER-67)`.

### Task 6: Ligar no card e na página

**Files:**
- Modify: `frontend/src/pages/settings/ProviderCard.tsx`, `ProviderCard.module.css`, `SettingsPage.tsx`, `docs/architecture.md`
- Test: `frontend/src/pages/settings/ProviderCard.test.tsx`, `SettingsPage.test.tsx`

**Interfaces:**
- Consumes: Tasks 1, 3, 4, 5.
- Produces: `ProviderCard` com props `{ provider, now, testing: boolean, onTest: (p) => void, onSaveKey: (p, value) => Promise<SaveKeyError | null>, onDisconnect: (p) => void, onSignIn?: (p: Provider) => void, ref? }`. A PER-68/69 só passam `onSignIn` pela `SettingsPage`.

Mudanças no card:
- O painel aberto renderiza `<ManagePanel>` no lugar do Alert de ambiente e do Disconnect atuais.
- `<ConnectionAlert>` depois do painel (ou de `.main`, com o painel fechado), margem `0 23px 20px`.
- "Replace key" do Alert abre o painel e liga `editingKey` (estado `editandoChave` no card).
- Testando: última linha do card "Testing connection…" e "Manage" desabilitado.
- Badge: `test_rejected` → "Error" (decisão 4).
- Login do card desconectado: `disabled={!onSignIn}` e `onClick={() => onSignIn?.(p)}`.
- `SettingsPage` passa `testing.has(p.id)`, `testConnection`, `saveApiKey` (sem `onSignIn`).

- [ ] **Step 1: Testes que falham:**
  - `ProviderCard.test.tsx`: `expired shows the alert with the panel closed`; `testing replaces the last line and disables Manage`; `Replace key opens the panel in edit mode`; `rejected badge says Error`; ajustar o teste de ambiente da PER-66 ao novo layout (linha ⓘ em vez de Alert).
  - `SettingsPage.test.tsx`: `tests the connection from the panel` (abre Manage, clica Test connection, POST, toast, recarrega com "Last tested just now"); `switches to API key and saves` (select → diálogo → digita → Save key → PUT e POST na ordem, toast "API key saved", nenhum texto com a chave); `never shows secrets` continua passando com os campos novos na resposta (incluir `last_test.message: "segredo sk-xyz"` e `account: "joao@example.com"` na fixture do teste e conferir que não aparecem).
- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/pages/settings`.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Rodar** `npx vitest run src/pages/settings` e `npm run typecheck` → PASS.
- [ ] **Step 5: `docs/architecture.md`:** na linha da tela `settings`, acrescentar: "o painel Manage (PER-67) testa a conexão (`POST /test`), troca para API key (`PUT /credential` + teste) e mostra os avisos de expirada/falha pelo `status_reason`; Reconnect e Sign in again esperam o `onSignIn` das PER-68/69".
- [ ] **Step 6: Conferir no navegador** contra os frames `117:910`, `117:3387`, `117:1432`, `117:1573`, `117:1825`, `117:1182`, `117:1045` (Vite na 5167 com a API local, ou respostas forjadas no `fetch` pelo console). Ajustar espaçamentos para bater com o Figma.
- [ ] **Step 7: Suíte do front completa:** `cd frontend && npm test && npm run build` → tudo verde. Back não mudou; `PYTHONPATH=src python3 -m tests.parallel` só se algum arquivo Python mudar.
- [ ] **Step 8: Commit** `feat: painel Manage ligado ao card de provedor (PER-67)` (e `docs: …` separado se preferir).
