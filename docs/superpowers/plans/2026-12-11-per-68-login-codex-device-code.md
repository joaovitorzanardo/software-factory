# PER-68 · Login do Codex por dispositivo (device code) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O botão "Sign in with ChatGPT" do card do Codex abre um diálogo que pede um device code à API, mostra a URL e o código (com copiar e contagem regressiva), acompanha a aprovação por polling e trata expirado, negado, falha, erro de rede e sucesso.

**Architecture:** Tudo no front, em `frontend/src/pages/settings/`. O hook `useCodexSignIn` é a máquina de estados (POST → polling do GET a cada `interval` s → estado terminal; DELETE ao cancelar). Os componentes só desenham: `SignInDialog` (casca com cabeçalho e rodapé, reaproveitada pela PER-69), `SignInStep`, `CopyButton` e `CodexSignInDialog` (os estados do Figma). O `SettingsPage` liga o card ao hook e recarrega a lista ao conectar. Nenhuma mudança no back: as rotas `/api/providers/codex/signin*` já existem (PER-43).

**Tech Stack:** React 19 + TypeScript, CSS Modules, Vitest + Testing Library (fake timers). Nenhuma dependência nova.

**Spec:** https://linear.app/joao-vitor-zanardo/issue/PER-68 (épica PER-11). Não há spec em arquivo: as decisões estão abaixo. Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`, seção `259:4359`; diálogos `117:2073` (aguardando), `117:2225` (expirado), `117:2375` (negado), `117:2523` (conectado).

## Contrato da API (já existe, `src/software_factory/providers/http_api.py`)

| Ação | Rota | Resposta |
|--|--|--|
| Começar | `POST /api/providers/codex/signin` | `{signin_id, method: "device_code", url, user_code, interval, expires_at}`; 409 `env_managed`, 503 `master_key_missing`, 502 `provider_unavailable` |
| Polling | `GET /api/providers/codex/signin/{id}` | `{state: "pending"\|"connected"\|"expired"\|"denied"\|"failed", message, error, provider?}`; `provider` (mesma forma de `Provider`) só com `connected`; 404 `signin_not_found`; 502 `provider_unavailable` |
| Cancelar | `DELETE /api/providers/codex/signin/{id}` | 204 / 404 |

`message` vem em português e livre: **nunca renderizar**. `pending` com `error: "provider_unavailable"` é só "continua esperando". Um `POST` novo descarta o fluxo anterior do mesmo provedor no servidor.

## Decisões tomadas

O usuário dispensou as perguntas (tasks em paralelo). As marcadas **[revisar]** divergem do Figma ou da issue.

1. **[revisar] Sucesso segue o frame renderizado `117:2523`**, não o texto da issue: título do diálogo sem "×", círculo verde com ✓, "Codex connected" e, embaixo, `accountLine(provider)` ("Signed in as j•••@gmail.com · Plus plan"). Sem conta exibível, a linha é "Your ChatGPT account is ready to use with Codex.". Botão "Done" verde (`color/status/success`), à direita.
2. **[revisar] Passo 1 mostra "1" até o usuário clicar em algum "Open sign-in page ↗"**, depois "✓" (a issue: "✓ quando aberto"). A cor do círculo segue o Figma (`color/status/neutral`) nos dois casos, não `color/status/success`.
3. **[revisar] Dois botões Primary "Open sign-in page ↗"** (passo 1 e rodapé), como no Figma, apesar da regra "1 Primary por tela". Nos estados terminais o rodapé troca para a ação de recomeçar.
4. **[revisar] Estado "Starting"** (sem desenho): o diálogo abre na hora com cabeçalho, spinner "Requesting a code…" e só "Cancel" no rodapé. Se o POST falha, o diálogo fecha e sai um toast (decisão 6).
5. **[revisar] `failed` e 404 do polling** (sem desenho): mesmo layout do expirado/negado. `failed` → "Sign-in failed." + "Try again"; 404 → "This sign-in is no longer valid." + "Get a new code".
6. **Erros por toast** (Toast `error`):
   - POST 502 ou falha de rede: "Couldn't start sign-in" + "Retry" (refaz o POST).
   - POST 409: "Codex is set by an environment variable." sem Retry.
   - POST 503: "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server." sem Retry.
   - GET 502 ou falha de rede: o polling **para**, toast "Couldn't check sign-in status" + "Retry" (retoma o polling). O diálogo continua em "Waiting for approval…". Um toast por parada, não um por tentativa.
7. **Contagem regressiva** "Code expires in m:ss" a partir de `expires_at`, tique de 1 s. Ao chegar a 0 o front vai sozinho para "expired" e para o polling (o servidor diria o mesmo no próximo GET).
8. **Cancelar** ("Cancel", "×", Esc) chama `DELETE` sem esperar nem mostrar erro (404 é normal) e fecha. Nos estados terminais também (o DELETE é inofensivo). Desmontar a tela com fluxo ativo também cancela. No "connected" Esc e "Done" só fecham.
9. **Ao conectar**, a lista recarrega na hora (`reload` do `useProviders`), com o diálogo ainda aberto, para o card ficar "Connected" atrás dele. Toast "Codex connected" não existe: o diálogo já é o feedback.
10. **Copiar** usa `navigator.clipboard.writeText`; sucesso = toast `saved` "Link copied" / "Code copied"; falha = toast `error` "Couldn't copy". O ícone de copiar é CSS (dois retângulos, como no Figma), sem asset.
11. **Spinner e ✓ são CSS** (o Figma desenha o ✓ como texto sobre uma elipse). O logo reaproveita `pages/settings/icons/codex.svg`.
12. **Fronteira com a PER-67** (roda em paralelo): esta task só habilita o botão de login do card **desconectado** do Codex e expõe `onSignIn(p: Provider)` no `ProviderCard`. O "Reconnect" do painel Manage é da PER-67, que deve chamar o mesmo `onSignIn`. Claude segue desabilitado (PER-69). Mexer o mínimo em `ProviderCard.tsx` e `SettingsPage.tsx` para o merge ser simples.
13. **Componentes novos ficam em `pages/settings/`** (só Settings usa; a PER-69 também é Settings). `ExternalLinkButton` (em `components/Button.tsx`) ganha `variant?: "primary" | "secondary"` (padrão `"secondary"`).

## Global Constraints

- Textos da UI em inglês, exatamente os do Figma/decisões; comentários, docs e commits em português.
- Commits `<tipo>: <descrição> (PER-68)`, com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Hex só em `styles/tokens.css`; o resto usa `var(--…)`. Nenhum token novo.
- Nada de segredo na tela: só `url`, `user_code` e `accountLine(provider)`. Nunca renderizar `message`, `error` cru nem `signin_id`.
- Front só fala com `/api/*` via `apiGet`/`apiSend` (`api/client.ts`); 401 é do `AuthNotice` (não mostrar toast em `UnauthorizedError`).
- Testes do front com `TZ=UTC` (já em `vite.config.ts`). Rodar só o arquivo afetado durante a task: `cd frontend && npx vitest run src/pages/settings/<arquivo>`; suíte completa (`npm test` e `npm run typecheck`) só na Task 4.
- Worktree `/home/joaov/projects/sf-wt/per-68`; `cd frontend && npm ci` antes da Task 1 (não há `node_modules`).
- Vite, se preciso: porta 5168. Não usar 8001 nem 5173.

## Review Focus

1. **Resposta de fluxo velho:** um GET do `signin_id` anterior que chega depois de "Get a new code" ou de "Cancel" não pode mudar o estado nem reabrir o diálogo. Teste na Task 1 (`ignora resposta de fluxo antigo`).
2. **Timers vazando:** fechar o diálogo, desmontar a página ou chegar a estado terminal para polling e contagem; nenhum `fetch` depois disso. Teste na Task 1 (`para o polling ao fechar` e `cancela ao desmontar`).
3. **Polling no ritmo do servidor:** nunca mais rápido que `interval` s, e o próximo GET só sai depois de a resposta anterior chegar (sem requisições sobrepostas). Teste na Task 1 (`respeita interval e não sobrepõe`).
4. **Clique duplo em "Sign in"/"Try again":** um só POST em voo. Teste na Task 1 (`um POST por vez`).
5. **Clipboard indisponível** (HTTP sem contexto seguro, permissão negada): toast de erro, sem exceção não tratada. Teste na Task 2 (`CopyButton mostra erro quando o clipboard falha`).

---

### Task 1: Hook `useCodexSignIn` e texto da contagem

**Files:**
- Create: `frontend/src/pages/settings/signin.ts` (tipos e `formatRemaining`)
- Create: `frontend/src/pages/settings/useCodexSignIn.ts`
- Test: `frontend/src/pages/settings/signin.test.ts`, `frontend/src/pages/settings/useCodexSignIn.test.tsx`

**Interfaces:**
- Consumes: `apiGet`, `apiSend`, `ApiError`, `UnauthorizedError` (`api/client.ts`); `useToast` (`components/Toast`); `Provider` (`./types`).
- Produces (em `signin.ts`):
  ```ts
  export type DeviceCodeStart = { signin_id: string; method: "device_code"; url: string; user_code: string; interval: number; expires_at: string };
  export type SignInStatus = { state: "pending" | "connected" | "expired" | "denied" | "failed"; message: string | null; error: string | null; provider?: Provider };
  export function formatRemaining(expiresAt: string, now: Date): string; // "m:ss", nunca negativo
  ```
- Produces (em `useCodexSignIn.ts`):
  ```ts
  export type CodexSignIn =
    | { phase: "closed" }
    | { phase: "starting" }
    | { phase: "waiting"; code: DeviceCodeStart; opened: boolean }
    | { phase: "expired" | "denied" | "failed" | "lost"; code: DeviceCodeStart; opened: boolean }
    | { phase: "connected"; provider: Provider | null };
  export function useCodexSignIn(onConnected: () => void): {
    state: CodexSignIn;
    start: () => void;      // POST; também é o "Get a new code"/"Try again"
    markOpened: () => void; // passo 1 vira ✓
    cancel: () => void;     // DELETE sem esperar + fecha
    close: () => void;      // fecha sem DELETE (usado no "connected")
  };
  ```

- [ ] **Step 1: Testes de `formatRemaining`** em `signin.test.ts`: `formatRemaining("2026-12-11T12:14:52Z", new Date("2026-12-11T12:00:00Z")) === "14:52"`; 65 s → `"1:05"`; 0,4 s → `"0:01"` (arredonda para cima); já passou → `"0:00"`.

- [ ] **Step 2: Testes do hook** em `useCodexSignIn.test.tsx`, com `vi.useFakeTimers()`, `fetchMock` e o helper `resposta(status, corpo)` no padrão de `useProviders.test.tsx`, dentro de `ToastProvider` + `AuthProvider`. Fixture `CODE = { signin_id: "s1", method: "device_code", url: "https://auth.openai.com/codex/device", user_code: "ABCD-1234", interval: 5, expires_at: <agora + 15 min> }`. Casos:
  - `start` → `phase "starting"`, depois `"waiting"` com `code` e `opened: false`; POST com header `X-Factory-UI: 1`.
  - `respeita interval e não sobrepõe`: nenhum GET antes de 5 s; GET em 5 s; com o GET pendurado, avançar 20 s não dispara outro; ao responder `pending`, o próximo sai 5 s depois.
  - `pending` com `error: "provider_unavailable"` continua em `waiting`.
  - `connected` com `provider` → `phase "connected"`, `onConnected` chamado uma vez, sem mais GETs.
  - `expired`, `denied`, `failed` → fase de mesmo nome (com `code`), sem mais GETs.
  - GET 404 → `"lost"`.
  - Contagem chega a 0 → `"expired"` sem GET novo.
  - GET 502 → continua `waiting`, sem mais GETs; toast "Couldn't check sign-in status"; clicar "Retry" faz um GET na hora.
  - POST 502 → `"closed"` + toast "Couldn't start sign-in" com "Retry"; POST 409 → toast "Codex is set by an environment variable." sem botão; POST 503 → toast "Can't save credentials: FACTORY_CREDENTIALS_KEY is not set on the server." sem botão; POST 401 → `"closed"` e nenhum toast.
  - `um POST por vez`: `start(); start()` com o POST pendurado → um só POST.
  - `cancel` em `waiting` → `DELETE /api/providers/codex/signin/s1`, `"closed"`; DELETE 404 não gera toast.
  - `para o polling ao fechar`: depois de `cancel`, avançar 60 s não gera `fetch`.
  - `ignora resposta de fluxo antigo`: GET de `s1` pendurado, `start()` de novo (POST devolve `s2`), resolver o GET de `s1` com `denied` → estado segue `waiting` com `s2`.
  - `cancela ao desmontar`: `unmount()` em `waiting` → DELETE de `s1`; nenhum GET depois.
  - `markOpened` → `opened: true`, mantido em `expired`.

- [ ] **Step 3: Rodar e ver falhar.** `cd frontend && npx vitest run src/pages/settings/signin.test.ts src/pages/settings/useCodexSignIn.test.tsx` → FAIL (módulos não existem).

- [ ] **Step 4: Implementar `signin.ts` e `useCodexSignIn.ts`.** Polling com `setTimeout` encadeado (o próximo só é agendado quando a resposta chega), não `usePolling`. Um contador de geração (`useRef<number>`) sobe a cada `start`/`cancel`/`close`/estado terminal; toda resposta e todo timer conferem a geração antes de mexer no estado. A contagem é um `setInterval` de 1 s ativo só em `waiting`, que compara `Date.now()` com `expires_at`. O hook não renderiza nada; o `now` da contagem fica no componente (Task 3).

- [ ] **Step 5: Rodar e ver passar.** Mesmo comando → PASS.

- [ ] **Step 6: Commit.** `git add frontend/src/pages/settings/signin*.ts frontend/src/pages/settings/useCodexSignIn*` e `git commit -m "feat: fluxo do device code do Codex no front (PER-68)"`.

### Task 2: Peças do diálogo (`SignInDialog`, `SignInStep`, `CopyButton`)

**Files:**
- Create: `frontend/src/pages/settings/SignInDialog.tsx` + `.module.css`
- Create: `frontend/src/pages/settings/SignInStep.tsx` + `.module.css`
- Create: `frontend/src/pages/settings/CopyButton.tsx` + `.module.css`
- Modify: `frontend/src/components/Button.tsx` (`ExternalLinkButton` ganha `variant` e `onClick`)
- Test: `frontend/src/pages/settings/SignInDialog.test.tsx`, `frontend/src/pages/settings/CopyButton.test.tsx`, `frontend/src/components/Button.test.tsx`

**Interfaces:**
- Consumes: `Dialog` (`components/Dialog`, já tem `width={560}` com o padding do frame `117:1953`), `Button`, `useToast`.
- Produces:
  ```ts
  // Casca do diálogo de login (Figma Dialog/Header 267:4228 + Dialog/Footer 267:4237). `onClose` ausente = sem "×".
  export function SignInDialog(props: { logo: string; title: string; description: string; onClose?: () => void; onEscape: () => void; footer: ReactNode; children: ReactNode }): JSX.Element;
  export function SignInStep(props: { number: number; done: boolean; title: string; children: ReactNode }): JSX.Element;
  export function CopyButton(props: { value: string; label: string /* aria-label, ex. "Copy code" */; copiedMessage: string }): JSX.Element;
  export function ExternalLinkButton(props: { href: string; children: string; size?: ButtonSize; arrow?: boolean; variant?: "primary" | "secondary"; onClick?: () => void }): JSX.Element;
  ```

Medidas do Figma (frame `117:2073`, diálogo 560 de largura):
- Cabeçalho: linha com logo 40×40 (`color/bg/control`, raio 6, imagem 24×24 centrada), título `UI/20 Semi Bold` (20/28) e "×" (botão 34×34, fundo `color/bg/surface`, borda `color/border/hover`, raio 6, `aria-label="Close"`); gap 12. Descrição `UI/13 Regular` `color/text/secondary` 12 px abaixo.
- Passo: círculo 28×28, raio 14, fundo `color/status/neutral`, borda 1 px `color/border/divider`, texto `UI/13 Regular` `color/bg/canvas` ("1"/"2" ou "✓"); título `UI/14 Medium` `color/text/primary` a 12 px do círculo (x 68 vs 28); conteúdo alinhado ao título; 28 px entre o fim do passo 1 e o círculo do passo 2.
- `CopyButton`: 30×30, fundo `color/bg/canvas`, borda `color/border/divider`, raio 4; ícone = dois retângulos 10×12 com borda 1 px `color/text/secondary`, raio 1, em (7,6) e (10,9).
- Rodapé: o do `Dialog`, ações à direita, gap 8.

- [ ] **Step 1: Testes.**
  - `SignInDialog`: tem `role="dialog"` com nome acessível = `title`; "×" chama `onClose`; sem `onClose` não há botão "Close"; Esc chama `onEscape`; o `img` do logo tem `alt=""`.
  - `SignInStep`: mostra o número quando `done` é false e "✓" quando true; o círculo tem `aria-hidden`, e o título leva `"(done)"` só para leitor de tela quando `done` (`<span className={styles.visuallyHidden}>`, classe criada no CSS module do passo, no padrão de `OverviewPage.module.css:9`).
  - `CopyButton`: clique chama `navigator.clipboard.writeText(value)` (mock via `Object.assign(navigator, { clipboard: { writeText: vi.fn() } })`) e mostra o toast `copiedMessage`; `CopyButton mostra erro quando o clipboard falha` (writeText rejeita, ou `navigator.clipboard` indefinido) → toast "Couldn't copy".
  - `ExternalLinkButton`: `variant="primary"` gera `data-variant="primary"`; sem `variant`, `"secondary"`; `onClick` é chamado; `target="_blank"` e `rel="noopener noreferrer"` mantidos.
- [ ] **Step 2: Rodar e ver falhar.** `cd frontend && npx vitest run src/pages/settings/SignInDialog.test.tsx src/pages/settings/CopyButton.test.tsx src/components/Button.test.tsx` → FAIL.
- [ ] **Step 3: Implementar.** `SignInDialog` usa `Dialog` com `width={560}`, `labelledBy`/`describedBy` por `useId`, `onClose={onEscape}`. O "×" é `Button` com `className` para 34×34 (não criar variante nova).
- [ ] **Step 4: Rodar e ver passar.** Mesmo comando → PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: diálogo de login em passos e botão de copiar (PER-68)"`.

### Task 3: `CodexSignInDialog` com os estados

**Files:**
- Create: `frontend/src/pages/settings/CodexSignInDialog.tsx` + `.module.css`
- Test: `frontend/src/pages/settings/CodexSignInDialog.test.tsx`

**Interfaces:**
- Consumes: `CodexSignIn` e `formatRemaining` (Task 1); `SignInDialog`, `SignInStep`, `CopyButton`, `ExternalLinkButton` (Task 2); `accountLine` (`./providerTexts`); `codex.svg` (`./icons`).
- Produces:
  ```ts
  export function CodexSignInDialog(props: { state: Exclude<CodexSignIn, { phase: "closed" }>; onOpened: () => void; onRestart: () => void; onCancel: () => void; onDone: () => void }): JSX.Element;
  ```

Textos e layout (todos fixos):
- Cabeçalho: "Sign in with ChatGPT" / "Connect Codex securely using your ChatGPT account."; "×" = `onCancel`, exceto em `connected` (sem "×").
- `starting`: spinner 16×16 + "Requesting a code…"; rodapé só "Cancel".
- Passo 1 "Open the sign-in page": `ExternalLinkButton variant="primary"` "Open sign-in page" com `href={code.url}` e `onClick={onOpened}`; abaixo a URL (`UI/12 Regular`, `color/text/secondary`) com `CopyButton` (`label="Copy link"`, `copiedMessage="Link copied"`) encostado à direita da largura de 464.
- Passo 2 "Enter this code": caixa 464×68, fundo `color/bg/canvas`, borda `color/border/divider`, raio 4; código em Roboto Mono 30/45, `letter-spacing: 2px`, padding esquerdo 16, `color/text/primary` em `waiting` e `color/text/secondary` nos terminais; `CopyButton` (`label="Copy code"`, `copiedMessage="Code copied"`) a 12 px da borda direita. A issue fala em `Mono/13 Regular` maior: usar `font-family: var(--font-family-mono)` com 30/45 locais.
- Linha sob o código (`UI/12 Regular`): `waiting` → "Code expires in {formatRemaining}" (`color/text/secondary`); `expired` → "This code expired."; `denied` → "Access was denied in the browser."; `failed` → "Sign-in failed."; `lost` → "This sign-in is no longer valid." (todos `color/status/danger`, com `role="status"`).
- Só em `waiting`: spinner + "Waiting for approval…" (`UI/13 Regular`, secundária) alinhado ao círculo dos passos, ~30 px abaixo da linha anterior.
- Rodapé: `waiting` → "Cancel" + `ExternalLinkButton variant="primary"` "Open sign-in page" (também chama `onOpened`); `expired`/`lost` → "Cancel" + `Button variant="primary"` "Get a new code" (`onRestart`); `denied`/`failed` → "Cancel" + "Try again" (`onRestart`).
- `connected`: círculo 40×40 `color/status/success` com "✓" em `color/bg/canvas`; "Codex connected" (`UI/20 Semi Bold`) e, abaixo, `accountLine(provider)` ou "Your ChatGPT account is ready to use with Codex." (`UI/13 Regular`, secundária); rodapé só "Done" (108×36, fundo `color/status/success`, texto `color/bg/canvas` 12 px medium), foco inicial nele.
- Spinner: anel CSS 16×16 (borda 2 px `color/border/divider`, topo `color/status/success`), `animation: spin 0.8s linear infinite`, parado com `prefers-reduced-motion: reduce`; `aria-hidden`.
- A contagem: `const [now, setNow] = useState(() => new Date())` + `setInterval` de 1 s só em `waiting`.

- [ ] **Step 1: Testes** (render direto com cada `state`, fake timers onde houver contagem):
  - `waiting`: mostra "ABCD-1234", "https://auth.openai.com/codex/device", "Code expires in 15:00" e, após `advanceTimersByTime(8000)`, "Code expires in 14:52"; dois links "Open sign-in page" com `href` da API; clicar num deles chama `onOpened`; passo 1 mostra "1" com `opened: false` e "✓" com `opened: true`; "Cancel" e "Close" chamam `onCancel`.
  - `expired`: "This code expired.", botão "Get a new code" chama `onRestart`; sem "Waiting for approval…".
  - `denied`: "Access was denied in the browser." + "Try again"; `failed`: "Sign-in failed." + "Try again"; `lost`: "This sign-in is no longer valid." + "Get a new code".
  - `starting`: "Requesting a code…", só "Cancel" no rodapé, nenhum código.
  - `connected` com `provider("codex")` (fixture): "Codex connected", "Signed in as j•••@gmail.com · Plus plan", sem botão "Close", "Done" chama `onDone`; com `provider: null` → "Your ChatGPT account is ready to use with Codex.".
  - Nenhum estado renderiza `message` nem `signin_id`: com `message: "segredo-x"` no fixture de status, `queryByText(/segredo-x/)` é null (vale para o `connected`).
- [ ] **Step 2: Rodar e ver falhar.** `cd frontend && npx vitest run src/pages/settings/CodexSignInDialog.test.tsx` → FAIL.
- [ ] **Step 3: Implementar** com as medidas acima (CSS module, só `var(--…)`).
- [ ] **Step 4: Rodar e ver passar.** Mesmo comando → PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: diálogo de login do Codex com os estados do Figma (PER-68)"`.

### Task 4: Ligar ao card e à tela, docs e verificação

**Files:**
- Modify: `frontend/src/pages/settings/ProviderCard.tsx` (prop `onSignIn`)
- Modify: `frontend/src/pages/settings/SettingsPage.tsx` (hook + diálogo)
- Modify: `docs/architecture.md` (linha da `settings` em `pages/`)
- Test: `frontend/src/pages/settings/ProviderCard.test.tsx`, `frontend/src/pages/settings/SettingsPage.test.tsx`

**Interfaces:**
- Consumes: `useCodexSignIn` (Task 1), `CodexSignInDialog` (Task 3), `useProviders().reload`.
- Produces: `ProviderCard` aceita `onSignIn?: (p: Provider) => void` — é o gancho que o "Reconnect" da PER-67 vai usar.

- [ ] **Step 1: Testes.**
  - `ProviderCard`: Codex desconectado com `onSignIn` → "Sign in with ChatGPT" habilitado e chama `onSignIn(p)`; sem `onSignIn` → desabilitado; Claude desconectado segue desabilitado mesmo com `onSignIn`.
  - `SettingsPage` (fetch mock com `/api/providers` mostrando Codex `disconnected`, e as três rotas de sign-in): clicar "Sign in with ChatGPT" → diálogo "Sign in with ChatGPT" com o código; GET devolve `connected` com `provider` → "Codex connected" e um novo `GET /api/providers` sai sem esperar os 30 s do polling; "Done" fecha o diálogo e o foco volta para a página (o card); "Cancel" no `waiting` → `DELETE /api/providers/codex/signin/s1` e o diálogo some.
- [ ] **Step 2: Rodar e ver falhar.** `cd frontend && npx vitest run src/pages/settings/ProviderCard.test.tsx src/pages/settings/SettingsPage.test.tsx` → FAIL.
- [ ] **Step 3: Implementar.** No card, só o `disabled` e o `onClick` do botão de login mudam (`disabled={!(p.id === "codex" && onSignIn)}`). No `SettingsPage`, `const signin = useCodexSignIn(reload)`; `onSignIn` chama `signin.start()` só para `codex`; `{signin.state.phase !== "closed" && <CodexSignInDialog state={signin.state} onOpened={signin.markOpened} onRestart={signin.start} onCancel={signin.cancel} onDone={signin.close} />}`. Não reorganizar o resto dos arquivos (PER-67 mexe neles em paralelo).
- [ ] **Step 4: Rodar e ver passar.** Mesmo comando → PASS.
- [ ] **Step 5: Docs.** Em `docs/architecture.md`, no trecho da tela `settings` (linha de `pages/`), acrescentar: "O login do Codex (PER-68) abre `CodexSignInDialog`: `useCodexSignIn` faz `POST /api/providers/codex/signin`, consulta o GET a cada `interval` s (sem sobrepor; para em estado terminal, em erro de rede até o Retry e ao fechar) e cancela com `DELETE`; `SignInDialog`, `SignInStep` e `CopyButton` servem também ao login do Claude (PER-69). O `message` da API nunca aparece." README não muda (nenhum comando novo).
- [ ] **Step 6: Suíte completa.** `cd frontend && npm run typecheck && npm test` → sem erro e tudo PASS. O back não mudou; rodar `PYTHONPATH=src python3 -m unittest tests.test_providers_signin_api` só se algum arquivo Python tiver sido tocado (não deveria).
- [ ] **Step 7: Conferência visual.** `cd frontend && npx vite --port 5168` com o back de dev (ou mock de fetch na galeria, se o back não estiver de pé); abrir Settings, "Sign in with ChatGPT" e comparar cada estado com os screenshots do Figma (`get_screenshot` em `117:2073`, `117:2225`, `117:2375`, `117:2523`): posições do passo, caixa do código, rodapé e diálogo de sucesso. Corrigir o que divergir sem contrariar as decisões **[revisar]**.
- [ ] **Step 8: Commit.** `git commit -m "feat: login do Codex a partir do card de provedor (PER-68)"` (inclui `docs/architecture.md`).
