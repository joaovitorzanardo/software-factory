# Ações pela UI (responder, parar e aprovar merge sensível) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ligar na GUI as três ações da fábrica (Answer, Stop e Approve merge) às rotas `POST /api/executions/{ref}/answer|stop|approve-merge` da PER-53, no detalhe da execução, na Overview e na linha expandida da Executions.

**Architecture:** Só front (`frontend/src`); o backend da PER-53 e os campos da PER-75 (`sha`, `files`, `merge_approval`, `answerable` em `question` e em `needs_you`) já estão na `main`. Um cliente fino (`api/actions.ts`) chama as rotas; um hook (`api/useActionRunner.ts`) cuida de "enviando", toast Saved/Error com Retry e recarga. Os diálogos de Stop e Approve merge ficam em `components/` porque Overview e detalhe usam; o bloco de resposta fica no detalhe. Overview e linha expandida levam o "Answer" ao detalhe com o foco no campo.

**Tech Stack:** React + Vite + TypeScript, react-router, Vitest + Testing Library (`cd frontend && npm test`).

**Spec:** issue PER-62 (Linear) + Figma `eLOI66VDQzsrco0jfPR90Q`: aguardando resposta `141:2927` (bloco "Pending question" `141:3279`, `Action bar` `141:2946`), confirm stop `141:3287` (diálogo `141:3619`), sensitive merge `141:3628` (diálogo `141:3985`), linha expandida `214:5120`, `Confirm dialog` `122:2386`, `Toast` `122:2395`. Decisões do mock: `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` (decisão 8).

## Decisões (tomadas sem brainstorming; revisar no PR)

1. **Texto do diálogo Stop = Figma `141:3619` = decisão 8 da PER-31:** "Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume." A issue cita outro texto ("This pauses the issue in Linear…"), mas diz "corrigido conforme a PER-31", e a PER-73 registrou a divergência; Figma e PER-31 concordam, e a memória do projeto manda seguir o Figma.
2. **"with squash" é texto fixo.** A fábrica sempre faz merge com `merge_method: "squash"` (`github/client.py:123`); nenhum GET traz o método antes do merge. Texto: "Merges commit {sha_short} with squash."
3. **Onde cada ação aparece (o Figma manda):**
   - Detalhe: `Action bar` com **Stop primeiro** e depois Answer ou Approve merge (Figma `141:2946`: Stop à esquerda, Answer à direita). Isso inverte a ordem atual do `ActionBar` da PER-60. Bloco "Answer" (pergunta + campo) abaixo do cabeçalho.
   - Overview (`QuestionCard`): Answer e Approve merge. Sem Stop (o Figma não mostra Stop na Overview).
   - Linha expandida: só Answer (Figma `214:5120`). Sem Stop nem Approve merge; "Open execution →" leva ao detalhe, onde estão.
4. **Answer some em pergunta de merge sensível, em todo lugar.** A tabela de APIs da issue manda mostrar Answer só com `merge_approval: false`, e a rota `/answer` dá 409 nesse caso. Na Overview, o item de merge sensível fica só com "Approve merge", que vira `primary` (é a única ação); muda o teste da PER-58 "approve merge comes before answer".
5. **Answer e Approve merge exigem `question.answerable`** (pergunta órfã de run anterior não oferece ação, PER-75). Approve merge exige também `question.sha` (sem sha a rota não aceita).
6. **"Answer" fora do detalhe navega com `state: { focus: "answer" }`** (a Executions passa também `from`, para o "← All issues" voltar à lista). O detalhe foca o campo quando ele monta com esse state. No detalhe, o Answer do `Action bar` foca o campo e rola até ele.
7. **Esconder localmente após sucesso** (a pergunta só fecha quando o webhook chega, PER-73): cada tela guarda um `Set` com o `comment_id` das perguntas respondidas/aprovadas e esconde ações e item enquanto o GET ainda as trouxer. Stop: o detalhe esconde o botão após sucesso até o estado sair de `running`/`waiting`.
8. **Erros:** toast Error com "Retry" que reenvia a mesma requisição; o texto digitado fica no campo. Mensagens: "Couldn't post the answer", "Couldn't stop {ref}", "Couldn't approve the merge". Em 409 a tela também recarrega o estado (a ação some se o estado mudou). 401 não mostra toast (a casca já trata). O `detail` em português da API nunca aparece.
9. **Sucesso:** toast Saved "Answer posted" / "Stopped · resumes from To Do" / "Merge approved", também para `already_posted`/`already_paused`; fecha o diálogo, limpa o campo e chama `reload()`.
10. **Spinner do botão enviando:** `Button` ganha `busy` (desabilita, `aria-busy`, spinner em `currentColor` antes do texto). O `Spinner` dos logins (`pages/settings`) continua lá; o do botão é outro desenho (cor do texto, 12 px).
11. **Temporal fora:** Overview mantém o comportamento da PER-58 (ações desabilitadas). No detalhe, com `temporal_available: false`, Stop aparece desabilitado; Answer/Approve merge já somem porque `answerable` vem `false`.
12. **`waitingText`** sai de `pages/overview/overview.ts` para `components/format.ts` (uma tela não importa de outra) e serve ao bloco Answer ("waiting 2d · times out in 5d").

## Global Constraints

- O front só fala com `/api/*`; ações por cookie mandam `X-Factory-UI: 1` (o `apiSend` já manda).
- Textos derivados vêm da API; o front não monta regra de negócio além de ler `state`, `merge_approval`, `answerable`, `sha`.
- Copy exata: "Answer", "Write your answer…", "Your answer is posted as a reply in the Linear thread.", "Stop {ref}?", "Approve merge of {ref}?", "The review approved this PR, but it changes sensitive files:", "Merges commit {sha_short} with squash.", "Cancel", "Stop", "Approve merge", "Retry".
- Resposta: 1 a 10.000 caracteres depois de `trim()`; vazia não envia.
- Tokens: `--color-status-danger` (Stop, já no `Button` danger), `--color-status-attention` (bloco Answer), `--font-mono-12-regular` (arquivos e commit).
- Medidas do bloco Answer e dos diálogos: pegar com `get_design_context` nos nós `141:3279`, `141:3619` e `141:3985` (sessão Figma read-only) e conferir a tela, não só o kit.
- Sem dependência nova. Testes: `cd frontend && npx vitest run <arquivo>` durante a task; `npm test` no fim.
- Docs e commits em português; commits `feat|fix|docs: … (PER-62)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- Clique duplo em "Answer"/"Stop"/"Approve merge" enquanto envia: o segundo clique não pode mandar outra requisição (botão `busy` desabilita; `run` ignora chamada com `busy`). Teste na Task 3.
- Polling durante o envio ou depois do sucesso re-renderiza o detalhe: o texto digitado não pode sumir nem o bloco reaparecer antes do webhook. Testes nas Tasks 5 e 6.
- Esc ou Cancel com o envio em voo: o `ConfirmDialog` já bloqueia o fechamento com `busy`; o diálogo não pode fechar e deixar o toast órfão. Teste na Task 4.
- 409 do approve-merge porque houve push depois: toast Error e recarga (o novo sha chega no próximo GET); clicar de novo usa o sha novo, nunca o antigo guardado no Retry. Teste na Task 7 (Retry relê o item atual).
- Navegar para outra issue com um diálogo aberto ou uma resposta digitada: o estado local é por `ref` (o bloco usa `key={comment_id}`), não vaza para outra issue. Teste na Task 6.

---

### Task 1: `Button` com `busy` e `ConfirmDialog` com spinner

**Files:**
- Modify: `frontend/src/components/Button.tsx`, `frontend/src/components/Button.module.css`, `frontend/src/components/ConfirmDialog.tsx`
- Test: `frontend/src/components/Button.test.tsx`, `frontend/src/components/ConfirmDialog.test.tsx`

**Interfaces:**
- Produces: `Button` aceita `busy?: boolean` → `disabled`, `aria-busy="true"` e `<span data-testid="button-spinner" aria-hidden="true">` antes de `children`. `ConfirmDialog` com `busy` passa `busy` ao botão de confirmação.

- [ ] **Step 1: Testes que falham**
  - `Button.test.tsx` `"busy desabilita, marca aria-busy e mostra o spinner"`: `render(<Button busy>Stop</Button>)`; `getByRole("button", { name: "Stop" })` está `disabled`, tem `aria-busy="true"` e contém `getByTestId("button-spinner")`. Sem `busy`: sem `aria-busy` e sem spinner.
  - `ConfirmDialog.test.tsx` `"busy põe o spinner no botão de confirmação"`: com `busy`, o botão `"Stop"` tem `aria-busy="true"` e o `"Cancel"` não.
- [ ] **Step 2:** `cd frontend && npx vitest run src/components/Button.test.tsx src/components/ConfirmDialog.test.tsx` → FAIL.
- [ ] **Step 3: Implementar.** CSS: `.spinner` 12×12, `border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%`, animação de giro, `animation: none` com `prefers-reduced-motion`; `.button[aria-busy="true"] { gap: var(--space-6) }`. `disabled={busy || disabled}`.
- [ ] **Step 4:** mesmo comando → PASS.
- [ ] **Step 5: Commit** `feat: botão com estado enviando e spinner (PER-62)`.

---

### Task 2: Tipos da pergunta, cliente das ações e `waitingText` em `components/`

**Files:**
- Modify: `frontend/src/api/types.ts`, `frontend/src/pages/execution-detail/types.ts`, `frontend/src/pages/executions/types.ts`, `frontend/src/pages/overview/types.ts`, `frontend/src/pages/overview/overview.ts`, `frontend/src/pages/overview/QuestionCard.tsx`, `frontend/src/components/format.ts`
- Create: `frontend/src/api/actions.ts`
- Test: `frontend/src/api/actions.test.ts`, `frontend/src/components/format.test.ts` (mover os casos de `waitingText` de `pages/overview/overview.test.ts`)

**Interfaces:**
- Produces:
  ```ts
  // api/types.ts — formato de question_json (ui/assemble.py)
  export type QuestionData = {
    text: string | null; reason: string | null; reason_text: string | null;
    created_at: string | null; expires_at: string | null; expires_soon: boolean;
    comment_id: string | null; merge_approval: boolean; files: string[];
    sha: string | null; sha_short: string | null; answerable: boolean;
  };
  // IssueExpandedData.question: QuestionData | null
  // api/actions.ts
  export type AnswerResult = { status: "posted" | "already_posted"; comment_id: string };
  export type StopResult = { status: "paused" | "already_paused" };
  export type ApproveMergeResult = { status: "posted" | "already_posted"; comment_id: string; sha: string };
  export function postAnswer(ref: string, text: string): Promise<AnswerResult>;
  export function postStop(ref: string): Promise<StopResult>;
  export function postApproveMerge(ref: string, sha: string): Promise<ApproveMergeResult>;
  // components/format.ts
  export function waitingText(since: string | null, expiresAt: string | null, now: Date): string;
  ```
  `NeedsYouItem` passa a ser `QuestionData & { identifier; issue_id; title; stage; waiting_since }`. `ExecutionItem` vira `IssueExpandedData` puro e `ExecutionHeaderData` perde o `Omit`/`merge_approval?` (ficam redundantes).

- [ ] **Step 1: Testes que falham** em `api/actions.test.ts` (fetch mockado como em `client.test.ts`):
  - `postAnswer("COM-89", "30s")` faz `POST /api/executions/COM-89/answer` com corpo `{"text":"30s"}` e cabeçalho `X-Factory-UI: 1`; devolve o JSON.
  - `postStop("COM 89")` faz `POST /api/executions/COM%2089/stop` sem corpo.
  - `postApproveMerge("COM-89", "a1b2c3d4…")` manda `{"sha": "<sha completo>"}` para `/approve-merge`.
  - 409 rejeita com `ApiError` de `status` 409.
- [ ] **Step 2:** `npx vitest run src/api/actions.test.ts` → FAIL.
- [ ] **Step 3: Implementar** `actions.ts` sobre `apiSend` (ref com `encodeURIComponent`). Mover `waitingText` (com `parse`/`decorrido`/`restante`, se só ele usa) para `components/format.ts`; `QuestionCard` importa de lá. Ajustar os tipos; `npx tsc --noEmit -p .` limpo.
- [ ] **Step 4:** `npx vitest run src/api src/components/format.test.ts src/pages/overview` → PASS.
- [ ] **Step 5: Commit** `feat: cliente das ações e tipos da pergunta (PER-62)`.

---

### Task 3: `useActionRunner` (enviando, toasts, Retry e 409)

**Files:**
- Create: `frontend/src/api/useActionRunner.ts`
- Test: `frontend/src/api/useActionRunner.test.tsx`

**Interfaces:**
- Consumes: `useToast()` (`components/Toast.tsx`), `ApiError`, `UnauthorizedError`.
- Produces:
  ```ts
  export type ActionSpec = {
    send: () => Promise<unknown>;
    saved: string;           // toast Saved
    failed: string;          // toast Error
    onSuccess?: () => void;
    onConflict?: () => void; // 409
  };
  export function useActionRunner(): { busy: boolean; run: (spec: ActionSpec) => Promise<boolean> };
  ```
  `run` devolve `true` no sucesso. Com `busy` já `true`, devolve `false` sem chamar `send`. Erro (não 401) → toast `{ kind: "error", message: failed, action: { label: "Retry", onClick: () => run(spec) } }`; 409 chama `onConflict` antes do toast. 401 → `false`, sem toast.

- [ ] **Step 1: Testes que falham** (render com `ToastProvider`, componente de teste com botão que chama `run`):
  - `"sucesso mostra o toast Saved e chama onSuccess"`: `role=status` com `"Answer posted"`; `onSuccess` 1×.
  - `"busy durante o envio e segundo run ignorado"`: com `send` pendente, `busy === true`; segundo `run` → `false` e `send` 1×.
  - `"erro mostra toast Error com Retry que reenvia"`: `send` rejeita `new ApiError(502)`; `role=alert` com `"Couldn't post the answer"`; clicar `Retry` chama `send` de novo.
  - `"409 chama onConflict"`; `"401 não mostra toast"` (`UnauthorizedError`).
- [ ] **Step 2:** `npx vitest run src/api/useActionRunner.test.tsx` → FAIL.
- [ ] **Step 3: Implementar.** `busy` em `useRef` + `useState` (o ref barra o clique duplo no mesmo tick).
- [ ] **Step 4:** mesmo comando → PASS.
- [ ] **Step 5: Commit** `feat: hook das ações com toast e Retry (PER-62)`.

---

### Task 4: Diálogos `StopDialog` e `ApproveMergeDialog`

**Files:**
- Create: `frontend/src/components/StopDialog.tsx`, `frontend/src/components/ApproveMergeDialog.tsx`, `frontend/src/components/ApproveMergeDialog.module.css`
- Test: `frontend/src/components/StopDialog.test.tsx`, `frontend/src/components/ApproveMergeDialog.test.tsx`

**Interfaces:**
- Consumes: `ConfirmDialog` (+ `ConfirmDialog.MonoList`), Task 1.
- Produces:
  ```ts
  export function StopDialog(p: { open: boolean; issueRef: string; busy: boolean; onConfirm: () => void; onCancel: () => void }): JSX.Element;
  export function ApproveMergeDialog(p: { open: boolean; issueRef: string; files: string[]; shaShort: string; busy: boolean; onConfirm: () => void; onCancel: () => void }): JSX.Element;
  ```
  Stop: `tone="danger"`, `confirmLabel="Stop"`, título `Stop {issueRef}?`, descrição da decisão 1. Approve: `tone="primary"`, `confirmLabel="Approve merge"`, título `Approve merge of {issueRef}?`, descrição "The review approved this PR, but it changes sensitive files:", `MonoList` com `files`, e `<p>Merges commit <code>{shaShort}</code> with squash.</p>` (`code` em `--font-mono-12-regular`, cor primária; medidas do `141:3985`).

- [ ] **Step 1: Testes que falham**
  - Stop: título `"Stop COM-89?"`, texto exato da decisão 1, botões `["Cancel","Stop"]`; Esc e Cancel chamam `onCancel` e não `onConfirm`; `busy` → Esc não chama `onCancel` e `"Stop"` tem `aria-busy`.
  - Approve: título `"Approve merge of COM-89?"`; `listitem`s `["CLAUDE.md", ".factory.toml"]`; texto `"Merges commit a1b2c3d with squash."`; `"Approve merge"` chama `onConfirm`.
- [ ] **Step 2:** `npx vitest run src/components/StopDialog.test.tsx src/components/ApproveMergeDialog.test.tsx` → FAIL.
- [ ] **Step 3: Implementar** e acrescentar os dois diálogos ao `ComponentGallery` (como os outros componentes base).
- [ ] **Step 4:** mesmo comando + `src/components/ComponentGallery.test.tsx` → PASS.
- [ ] **Step 5: Commit** `feat: diálogos de Stop e Approve merge (PER-62)`.

---

### Task 5: Bloco `AnswerPanel` do detalhe

**Files:**
- Create: `frontend/src/pages/execution-detail/AnswerPanel.tsx`, `frontend/src/pages/execution-detail/AnswerPanel.module.css`
- Test: `frontend/src/pages/execution-detail/AnswerPanel.test.tsx`

**Interfaces:**
- Consumes: `QuestionData`, `waitingText` (Task 2), `Button busy` (Task 1).
- Produces:
  ```ts
  export function AnswerPanel(p: {
    question: QuestionData; now: Date; busy: boolean; autoFocus?: boolean;
    onSubmit: (text: string) => Promise<boolean>;   // true = enviado
    textareaRef?: React.Ref<HTMLTextAreaElement>;
  }): JSX.Element;
  ```
  `<section aria-label="Answer">`: pergunta (`question.text`), `waitingText(question.created_at, question.expires_at, now)`, `<textarea aria-label="Answer" placeholder="Write your answer…" maxLength={10000}>`, `Button variant="primary" busy={busy}` "Answer", nota "Your answer is posted as a reply in the Linear thread.". O texto é estado interno; envia `text.trim()`; limpa só quando `onSubmit` devolve `true`. Botão desabilitado com `trim()` vazio. Borda/realce em `--color-status-attention` (medidas do `141:3279`).

- [ ] **Step 1: Testes que falham**
  - `"mostra pergunta, tempos e nota"`: textos do Figma com `created_at` 2 dias e `expires_at` 5 dias depois de `now` → `"waiting 2d · times out in 5d"`.
  - `"vazio ou só espaços não envia"`: botão `disabled`; digitar `"   "` mantém `disabled`.
  - `"envia o texto sem espaços nas pontas e limpa no sucesso"`: `onSubmit` → `true`; chamado com `"30s"` a partir de `"  30s "`; campo vazio depois.
  - `"falha mantém o texto"`: `onSubmit` → `false`; campo continua `"30s"`.
  - `"autoFocus foca o campo"`; `"re-render com a mesma pergunta não apaga o texto"` (`rerender` com um `question` novo de mesmo conteúdo).
- [ ] **Step 2:** `npx vitest run src/pages/execution-detail/AnswerPanel.test.tsx` → FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4:** mesmo comando → PASS.
- [ ] **Step 5: Commit** `feat: bloco de resposta no detalhe da execução (PER-62)`.

---

### Task 6: Ações no detalhe da execução

**Files:**
- Modify: `frontend/src/pages/execution-detail/ActionBar.tsx`, `frontend/src/pages/execution-detail/ExecutionDetailPage.tsx`, `frontend/src/pages/execution-detail/ExecutionDetailPage.module.css`
- Test: `frontend/src/pages/execution-detail/ActionBar.test.tsx`, `frontend/src/pages/execution-detail/ExecutionDetailPage.test.tsx`

**Interfaces:**
- Consumes: Tasks 2–5.
- Produces: `ActionBar({ header, onStop, onAnswer, onApproveMerge, stopDisabled?, hideQuestion? })`. Regras: Stop (danger) primeiro, com `running`/`waiting` e `onStop`; depois, com `waiting` e `question.answerable` e não `hideQuestion`: `merge_approval && sha` → Approve merge (primary), `!merge_approval` → Answer (primary); depois os links de hoje.

- [ ] **Step 1: Testes que falham**
  - `ActionBar.test.tsx`: atualizar a ordem (`"waiting mostra Stop e depois Answer"` → nomes dos botões `["Stop","Answer"]`); `"pergunta não answerable não mostra Answer"`; `"merge sem sha não mostra Approve merge"`; `"hideQuestion esconde Answer e Approve merge, mantém Stop"`; `"stopDisabled desabilita Stop"`. A fixture `pergunta` passa a ser `QuestionData` completo com `answerable: true`.
  - `ExecutionDetailPage.test.tsx` (o `fetchMock` passa a olhar `init?.method === "POST"` antes do `startsWith("/api/executions/")`; fixture `waiting` = `DETAIL` com `state: "waiting"` e `question` answerable, `comment_id: "c1"`):
    - `"Answer posta a resposta e esconde o bloco"`: digitar e clicar o Answer do bloco → `POST /api/executions/COM-89/answer` `{"text":"30s"}`; toast `"Answer posted"`; bloco `region "Answer"` some e não volta no próximo poll (`LIVE_POLL_MS`) mesmo com o GET ainda trazendo a pergunta `c1`.
    - `"erro na resposta mostra Retry e mantém o texto"`: POST 502 → `role=alert` `"Couldn't post the answer"` com `Retry`; campo ainda `"30s"`; `Retry` reenvia.
    - `"Answer da barra foca o campo"`; `"chegar com state focus answer foca o campo"` (`montar({ pathname, state: { focus: "answer" } })`).
    - `"Stop confirma e pausa"`: clicar Stop abre o diálogo; `Cancel` fecha sem POST; de novo, `Stop` do diálogo → `POST …/stop`; toast `"Stopped · resumes from To Do"`; botão Stop some.
    - `"Approve merge envia o sha completo"`: pergunta com `merge_approval: true`, `files`, `sha`, `sha_short` → diálogo com os arquivos; confirmar → corpo `{"sha": "<sha completo>"}`; toast `"Merge approved"`.
    - `"409 recarrega o detalhe"`: POST 409 → um GET extra de `/api/executions/COM-89` logo depois.
    - `"Temporal fora desabilita Stop"`.
    - `"trocar de issue não leva o texto digitado"`: digitar em COM-89, navegar para COM-90 (botão `ir`) com pergunta `c2` → campo vazio.
- [ ] **Step 2:** `npx vitest run src/pages/execution-detail` → FAIL.
- [ ] **Step 3: Implementar** em `ExecutionDetailPage`: um `useActionRunner` para a página; estados `dialog: "stop" | "merge" | null`, `answered: Set<string>` (comment_ids) e `stopSent: boolean` (volta a `false` quando `header.state` sai de `running`/`waiting`). `hideQuestion = question?.comment_id != null && answered.has(comment_id)`. `AnswerPanel` com `key={question.comment_id ?? ref}`, renderizado entre `ActionBar` e `DetailCards` quando `waiting && answerable && !merge_approval && !hideQuestion`; `autoFocus` quando `location.state.focus === "answer"`. Handlers: `send` com `postAnswer(ref, text)`/`postStop(ref)`/`postApproveMerge(ref, question.sha)`; `onSuccess` atualiza o estado local, fecha o diálogo e chama `reload()`; `onConflict` chama `reload()`. Diálogos `StopDialog`/`ApproveMergeDialog` com `busy={runner.busy}`.
- [ ] **Step 4:** `npx vitest run src/pages/execution-detail` → PASS.
- [ ] **Step 5: Commit** `feat: Answer, Stop e Approve merge no detalhe da execução (PER-62)`.

---

### Task 7: Ações na Overview

**Files:**
- Modify: `frontend/src/pages/overview/QuestionCard.tsx`, `frontend/src/pages/overview/OverviewPage.tsx`
- Test: `frontend/src/pages/overview/QuestionCard.test.tsx`, `frontend/src/pages/overview/OverviewPage.test.tsx`

**Interfaces:**
- Consumes: Tasks 2–4. `QuestionCard` mantém a assinatura.
- Produces: `QuestionCard`: com `merge_approval` → só "Approve merge" (`primary`, só se `item.sha`); sem → só "Answer" (`primary`). `answerable`/`temporalDown` como hoje.

- [ ] **Step 1: Testes que falham**
  - `QuestionCard.test.tsx`: trocar `"approve merge comes before answer"` por `"merge approval shows only Approve merge"` (botões `["Approve merge"]`); `"merge approval without sha shows no button"`.
  - `OverviewPage.test.tsx` (o mock de fetch responde ao POST pelo `init.method`):
    - `"Answer opens the execution focused on the answer"`: a sonda mostra `/executions/COM-89` e um `data-testid="sonda-state"` com `{"focus":"answer"}`.
    - `"Approve merge confirms and hides the item"`: item com `merge_approval`, `files ["CLAUDE.md",".factory.toml"]`, `sha`, `sha_short "a1b2c3d"` → diálogo; Cancel sem POST; confirmar → `POST /api/executions/COM-89/approve-merge` com o sha completo; toast `"Merge approved"`; o card some mesmo com o próximo `/api/overview` ainda trazendo o item; `/api/overview` recarregado.
    - `"Approve merge error keeps the dialog and offers Retry"`: POST 502 → toast `"Couldn't approve the merge"` com `Retry`; o diálogo continua aberto.
    - `"Retry after 409 sends the current sha"`: 1º POST 409, o GET seguinte traz `sha` novo; `Retry` manda o sha novo.
- [ ] **Step 2:** `npx vitest run src/pages/overview` → FAIL.
- [ ] **Step 3: Implementar** em `OverviewPage`: `useActionRunner`, `merging: string | null` (identifier do item no diálogo) e `approved: Set<string>` (comment_ids); filtrar `needs_you` por `approved` (badge e "View all N" contam os visíveis). O `send` lê o item atual de `overview.data` pelo identifier na hora de enviar (decisão do Review Focus: o Retry não reusa sha velho). `onAnswer` → `navigate(executionPath(id), { state: { focus: "answer" } })`.
- [ ] **Step 4:** `npx vitest run src/pages/overview` → PASS.
- [ ] **Step 5: Commit** `feat: Answer e Approve merge na Overview (PER-62)`.

---

### Task 8: Linha expandida da Executions, docs e fechamento

**Files:**
- Modify: `frontend/src/pages/executions/ExpandedRow.tsx`, `frontend/src/pages/executions/ExecutionsPage.tsx`, `docs/architecture.md`, `README.md` (só se citar as ações da UI)
- Test: `frontend/src/pages/executions/ExecutionsTable.test.tsx`, `frontend/src/pages/executions/ExecutionsPage.test.tsx`

**Interfaces:**
- Consumes: `QuestionData` (Task 2).

- [ ] **Step 1: Testes que falham**
  - `ExecutionsTable.test.tsx`: `"waiting de merge sensível não mostra Answer"` (botões `["View diff","Open execution →"]`); `"pergunta não answerable não mostra Answer"`. O caso waiting existente usa `question.answerable: true`.
  - `ExecutionsPage.test.tsx`: `"Answer navega para o detalhe com foco"`: a rota de destino mostra o `ref` e `state.focus === "answer"` e `state.from` começando com `/executions`.
- [ ] **Step 2:** `npx vitest run src/pages/executions` → FAIL.
- [ ] **Step 3: Implementar.** `ExpandedRow`: Answer com `estado === "waiting" && item.question?.answerable && !item.question.merge_approval`. `ExecutionsPage`: `onAnswer` → `navigate(executionPath(id), { state: { from: location.pathname + location.search, focus: "answer" } })`.
- [ ] **Step 4:** `npx vitest run src/pages/executions` → PASS.
- [ ] **Step 5: Docs.** Em `docs/architecture.md` (frase de `pages/`), trocar "Stop, Answer e Approve merge só aparecem quando a PER-62 ligar os handlers do `ActionBar`." por: "As ações (PER-62) chamam `POST /api/executions/{ref}/answer|stop|approve-merge` por `api/actions.ts` e `api/useActionRunner` (botão `busy`, toast Saved/Error com Retry, recarga em 409); Stop sempre confirma (`StopDialog`) e só existe no detalhe; Approve merge abre `ApproveMergeDialog` no detalhe e na Overview; Answer da Overview e da linha expandida abre o detalhe com `state.focus = "answer"`; a pergunta respondida some localmente até o webhook fechá-la." Conferir o `README.md` e ajustar se mencionar as ações.
- [ ] **Step 6: Fechamento.** `cd frontend && npm test` e `npx tsc --noEmit -p .` (ou `npm run build`) limpos; `PYTHONPATH=src python3 -m tests.parallel` na raiz (nenhum Python muda, mas o fechamento pede a suíte).
- [ ] **Step 7: Commit** `feat: Answer da linha expandida com foco no detalhe (PER-62)` e `docs: ações pela UI na arquitetura (PER-62)`.
