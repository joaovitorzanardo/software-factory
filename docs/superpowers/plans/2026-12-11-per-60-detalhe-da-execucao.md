# PER-60 · Detalhe da execução (cabeçalho, KPIs e árvore de sessões): plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a página provisória `/executions/:ref` pela tela de detalhe com cabeçalho, `Action bar`, cinco cards, stepper, a árvore "Runs & sessions" (etapa → tentativa → sessão) e o cabeçalho da sessão selecionada (IA ou testes), tudo ao vivo por polling.

**Architecture:** Só front, em `frontend/src/pages/execution-detail/`. `ExecutionDetailPage` lê `ref` da rota e `?session=` da URL, busca `GET /api/executions/{ref}` (`useExecutionDetail`) e, para a sessão selecionada, `GET /api/sessions/{key}` (`useSessionDetail`). A árvore e o cabeçalho da sessão são componentes de apresentação; regras de exibição (rótulo da tentativa, sessão padrão, card 5h) ficam em funções puras de `detail.ts`. O backend já entrega tudo (PER-29, PER-72, PER-74 PR 2 = PER-76, Done); nada muda em `src/`.

**Tech Stack:** React 19, TypeScript, react-router 8, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** [PER-60](https://linear.app/joao-vitor-zanardo/issue/PER-60) + `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` (decisões 2, 5, 6 e 7) + `docs/architecture.md` (bloco "API de leitura da UI", parágrafo "Detalhe (PER-74, PR 2)"). Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`; sessão de IA `117:4519` (conteúdo `117:4563`, variante do card `Auth=API key`), testes rodando `117:4199` (`117:4243`), Codex por failover `117:4841` (`117:4885`); `Action bar` `122:2334`; `Pipeline track node` `117:3577`; `Live timer` `120:2211`. Conferir as três telas com `get_screenshot` antes de fechar cada task visual (memória "seguir o Figma").

## Global Constraints

- Só `var(--…)` fora de `styles/tokens.css` (hex solto quebra `tokens.test.ts`). Tokens da tela: `--color-status-running` (sessão rodando, anel), `--color-status-danger` (✕ e tempo/tokens de tentativa que falhou), `--color-status-attention`/`-bg` (tag "failover from Claude"), `--color-bg-row` (sessão selecionada), `--font-mono-12-regular`, `--font-mono-13-regular`, `--font-numeric-24-semi-bold`.
- O front não monta regra de negócio: estado, etapa, tentativas, totais, `cache_read_pct`, `window`, `auth_kind`, `failover_from`, `links.*` e `retry_hint` vêm da API. O front só escolhe o que mostrar e formata.
- UI em inglês (textos do Figma); comentários, nomes de teste, docs e commits em português. Commits `feat: … (PER-60)` / `docs: … (PER-60)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Uma tela não importa de outra (`docs/architecture.md`, `pages/`). O que só esta tela usa fica em `pages/execution-detail/`. Não mexer em `components/`, `api/`, `shell/` nem em outras páginas: PER-59 e PER-64 rodam em paralelo. Exceções: `docs/architecture.md` (Task 7).
- Fora do escopo: o log da sessão (PER-61) e o que Stop/Answer/Approve merge fazem (PER-62).
- Rodar só os testes da tela durante as tasks: `cd frontend && npx vitest run src/pages/execution-detail`; no fim, `npm test` e `npm run typecheck`. Vite, se precisar, na porta 5160.
- Caminhos a partir de `/home/joaov/projects/sf-wt/per-60`.

## Review Focus

1. **Troca de issue ou de sessão com resposta antiga em voo:** ao ir de COM-89 para COM-90 (ou trocar de sessão), dados da anterior não podem aparecer sob a nova. Testes nas Tasks 2 e 7 (`does not show the previous ref's data`, `session header follows the tree node while the detail loads`).
2. **`?session=` inválida ou de outra issue** (link velho, sessão apagada): cai na sessão padrão, sem tela vazia nem erro. Teste na Task 1 (`resolveSelection`) e na Task 7.
3. **Issue sem nenhuma sessão** (fila, falha antes da primeira sessão, `runs: []`) e **Temporal fora** (`temporal_available: false`, `state: null`, `steps: []`): a tela renderiza cabeçalho e cards com "—", a árvore mostra as etapas com "—" e o painel da sessão some. Testes nas Tasks 5 e 7.
4. **Campos `null` de banco antigo** (`tokens`, `cost_usd`, `window`, `auth_kind`, `failover_from`, `command`, `duration_s`, `attempt_limit`): "—", nunca `NaN`, `$0.00`, `undefined` ou `null%`. Testes nas Tasks 1, 4 e 6.
5. **Polling falha com a tela carregada:** mantém os dados e mostra `Alert` com "Retry"; 401 só deixa o `AuthNotice` da casca; 404 em carga posterior (issue apagada) troca para o estado "Issue not found". Testes na Task 7.

## Decisões para revisão

Ninguém acompanhou o brainstorming; estas foram tomadas pelo agente a partir do Figma, da PER-11/PER-31 e do código. As quatro primeiras são as que mais pedem revisão.

1. **Stop, Answer e Approve merge ficam escondidos até a PER-62.** `ActionBar` recebe handlers opcionais (`onStop`, `onAnswer`, `onApproveMerge`) e só renderiza o botão quando o handler existe; a página não passa nenhum agora. Botão que não faz nada (ou desabilitado sem motivo) seria pior. "View diff" e "View PR" são links e aparecem já.
2. **Card "5-hour window" segue a sessão selecionada** (PER-31, decisão 5): sessão por API key → `API key` / custo da sessão / `No 5-hour window (paid per token)`; sessão com `window` → `5-hour window` / fatia da sessão (`window.share`) / `<Claude|Codex> subscription · resets HH:MM` (`window.resets_at`); sessão de testes → usa a última sessão de IA da árvore; nenhuma sessão de IA com janela nem API key → `cards.window_share` da issue (primeiro provedor) com `<Provider> subscription`; sem nada → `—` / `No window data`. O valor é a fatia que a sessão usou, porque a API não dá a utilização total da janela por provedor (o 12% do mock não tem fonte).
3. **Resumo da sessão ("root cause found") não entra:** a API não grava (PER-76 deixou de fora). A segunda linha do cabeçalho mostra só a activity.
4. **"← All issues" volta com filtros via `location.state.from`:** o link vai para `state.from` quando ele começa com `/executions`, senão para `/executions`. A PER-59 (paralela) precisa navegar para o detalhe com `state={{ from: pathname + search }}`; anotar isso no PR.
5. **Rótulo das tentativas:** `round 0` = tentativa inicial, rotulada com o nome da etapa ("Implementation", como no mock); `round n` = `Attempt n`; a última tentativa de etapa com `attempt_limit` ganha ` of L` ("Attempt 3 of 5"). Etapa com uma só tentativa `round 0` (Planning) mostra as sessões direto sob a etapa, sem linha de tentativa.
6. **Abertura das tentativas:** começa aberta só a que contém a sessão selecionada; as outras ficam recolhidas (›). Selecionar uma sessão (pela URL ou clique) abre a tentativa dela; o usuário pode recolher/abrir qualquer uma.
7. **Sessão padrão:** a que está `running` (a última, se houver mais de uma); senão a última da árvore (última etapa, última tentativa, última sessão). A padrão não é escrita na URL; clicar grava `?session=<key>` com push (link direto e "voltar" do browser).
8. **Etapas na árvore:** a lista é a de `header.steps` (plan, implement, review, done); etapa sem nó em `runs` aparece com "—" (mock: Review e Done). Sem `steps` (Temporal fora), usa as etapas de `runs` na ordem plan, implement, review.
9. **Polling:** 5 s enquanto `header.state` é `running`, `waiting` ou `queued`, ou alguma etapa/tentativa está `running`; 30 s nos outros estados (para pegar retomadas). `useSessionDetail` usa o mesmo intervalo.
10. **Tempos ao vivo:** "Running for", o card "Total time" e a duração da sessão rodando contam a partir do valor da API com um relógio local (mesmo método do `LiveTimer`), resetado a cada resposta.
11. **Ícones de provedor copiados** de `pages/settings/icons/` para `pages/execution-detail/icons/` (regra de não importar de outra tela). Provedor desconhecido mostra só o nome, sem ícone.
12. **Campo "5h window" da sessão:** `window` → `+X%`; `auth_kind === "api_key"` → `n/a (API key)`; senão `—`. `window_text` (frase longa) vai no `title` do valor.
13. **Temporal fora:** `Alert` `attention` "Temporal is unreachable" / "State and stages may be out of date." acima dos cards; o resto renderiza com o que veio.
14. **Painel da sessão sem log:** abaixo do cabeçalho da sessão não entra nada agora; a PER-61 adiciona o log.

## Estrutura de arquivos

Tudo em `frontend/src/pages/execution-detail/`:

| Arquivo | Responsabilidade |
|---|---|
| `types.ts` | formato de `/api/executions/{ref}` e `/api/sessions/{key}` |
| `fixtures.ts` | respostas de exemplo com os valores do mock (COM-89), usadas pelos testes |
| `detail.ts` | funções puras: formatação, rótulos, sessão padrão, card 5h |
| `useExecutionDetail.ts` | polling do detalhe e da sessão; `useElapsed` |
| `ExecutionHeader.tsx` + `.module.css` | voltar, título, pill, links, linha de meta |
| `ActionBar.tsx` + `.module.css` | ações por estado |
| `DetailCards.tsx` + `.module.css` | os cinco cards |
| `RunsTree.tsx` + `.module.css` | árvore "Runs & sessions" |
| `SessionHeader.tsx` + `.module.css` | cabeçalho da sessão selecionada |
| `ProviderLabel.tsx` + `icons/claude.svg`, `icons/codex.svg` | ícone + nome do provedor |
| `ExecutionDetailPage.tsx` + `.module.css` | página: dados, seleção, estados |

---

### Task 1: Tipos, fixtures e regras puras (`detail.ts`)

**Files:**
- Create: `frontend/src/pages/execution-detail/types.ts`, `fixtures.ts`, `detail.ts`
- Test: `frontend/src/pages/execution-detail/detail.test.ts`

**Interfaces:**
- Produces (`types.ts`):
  - `TokensBlock = { input: number; output: number; cache_write: number; cache_read: number; in: number; total: number; cost_usd: number | null }`
  - `SessionWindow = { provider: string | null; share: number; resets_at: string }`
  - `TreeSession = { key: string; kind: string | null; activity: string | null; round: number | null; provider: string | null; model: string | null; started_at: string | null; duration_s: number | null; status: string | null; error: string | null; has_log: boolean; tokens?: TokensBlock | null; auth_kind?: "subscription" | "api_key" | null; failover_from?: string | null; window?: SessionWindow | null; window_text?: string | null; command?: string | null; exit_code?: number | null; failing_count?: number | null; failure_summary?: string | null }` (campos de IA ausentes em `kind === "run_tests"` e vice-versa)
  - `TreeAttempt = { round: number; status: string | null; started_at: string | null; duration_s: number | null; tokens: TokensBlock | null; sessions: TreeSession[] }`
  - `TreeStage = { stage: "plan" | "implement" | "review"; duration_s: number | null; tokens: TokensBlock | null; attempt_limit: number | null; attempts: TreeAttempt[] }`
  - `DetailCardsData = { total_time_s: number | null; tokens: TokensBlock & { cache_read_pct: number | null }; cost: { cost_usd: number | null; sessions_by_provider: Record<string, number> }; window_share: { provider: string; share: number }[] | null; fix_attempts: number }`
  - `ExecutionHeaderData = IssueExpandedData & { issue_id: string; project: { id: string; name: string } | null; type: string | null; epic: { identifier: string; title: string | null } | null; started_at: string | null; running_for_s: number | null }` (importa `IssueExpandedData` de `api/types`)
  - `ExecutionDetailResponse = { header: ExecutionHeaderData; cards: DetailCardsData; runs: TreeStage[]; temporal_available: boolean }`
  - `SessionDetail = TreeSession & { issue_id: string | null; stage: string | null; skills: string[]; outputs: string[]; finished_at: string | null; issue: { identifier: string; title: string | null } }`
- Produces (`fixtures.ts`): `DETAIL: ExecutionDetailResponse` (COM-89 "Fix checkout timeout", running, Commerce · Bug, started `2026-11-26T14:27:00`, running_for_s 272; cards 272 s, tokens total 124 600 / in 93 500 / out 31 100 / cache_read_pct 0.61, cost 0.84 com `{claude: 7, codex: 1}`, fix_attempts 3; steps plan done, implement running attempt 3/5, review e done not_started; runs: plan com 1 tentativa round 0 (`generate_plan`, claude, 108 s, 46 200 tokens); implement com rounds 0, 1, 2 failed e 3 running, a round 3 com `analyze_failure` (claude, subscription, window share 0.01, 41 s, 8 900 tokens: 6 100 in / 2 800 out, $0.06), `implement_fix` (claude, 19 s, 4 400) e `run_tests` running (`command: "npm test"`, 31 s)), uma sessão Codex com `failover_from: "claude"` na round 2, e uma sessão `auth_kind: "api_key"` em algum lugar; `SESSION_AI: SessionDetail` (`analyze_failure`, model `claude-opus-5-5`, skills `["systematic-debugging"]`, outputs `["analysis.md", "plan.md"]`, completed); `SESSION_TESTS: SessionDetail` (run_tests running). Datas em ISO com `Z`; os testes fixam `TZ=UTC` só onde comparam horário (ver Step 1).
- Produces (`detail.ts`):
  - `providerName(p: string | null): string` — `claude`→`Claude`, `codex`→`Codex`, outro → capitalizado, `null` → `—`.
  - `formatClock(iso: string | null, seconds?: boolean): string` — `HH:MM` ou `HH:MM:SS`, 24 h, hora local; `null`/inválido → `—`.
  - `formatStarted(iso: string | null): string` — `Nov 26, 14:27` (en-US, mês curto, 24 h).
  - `formatShare(share: number | null, sign?: boolean): string` — `0.12`→`12%`, positivo abaixo de 0,5% → `<1%`, `sign` prefixa `+`; `null` → `—`.
  - `tokensLine(t: TokensBlock | null): string` — `8.9K · 6.1K in · 2.8K out` (usa `formatTokens(…, "compact")`); `null` → `—`.
  - `attemptLabel(stage: TreeStage, attempt: TreeAttempt, withLimit: boolean): string` — decisão 5 (`STAGE_LABELS` de `components/StageLabel`).
  - `flattenSessions(runs: TreeStage[]): { session: TreeSession; stage: TreeStage; attempt: TreeAttempt; index: number; total: number }[]` — em ordem da árvore; `index` 1-based dentro da tentativa.
  - `resolveSelection(runs: TreeStage[], requested: string | null): string | null` — `requested` se existe na árvore; senão decisão 7; árvore sem sessões → `null`.
  - `windowCard(cards: DetailCardsData, runs: TreeStage[], selectedKey: string | null): { label: string; value: string; detail: string }` — decisão 2.
  - `isLive(data: ExecutionDetailResponse): boolean` — decisão 9.

- [ ] **Step 1: Escrever os testes que falham** em `detail.test.ts`. Horários são locais: compare `formatClock`/`formatStarted` com o valor montado de `new Date(iso)` (`expect(formatClock(iso)).toBe(\`${pad(d.getHours())}:${pad(d.getMinutes())}\`)`), sem depender do fuso da máquina. Casos:
  - `providerName`: `"claude"`→`"Claude"`, `"codex"`→`"Codex"`, `"gemini"`→`"Gemini"`, `null`→`"—"`.
  - `formatShare(0.12)`→`"12%"`, `formatShare(0.01, true)`→`"+1%"`, `formatShare(0.001)`→`"<1%"`, `formatShare(0)`→`"0%"`, `formatShare(null)`→`"—"`.
  - `tokensLine({…, total: 8900, in: 6100, output: 2800})`→`"8.9K · 6.1K in · 2.8K out"`; `tokensLine(null)`→`"—"`.
  - `attemptLabel`: round 0 de implement → `"Implementation"`; round 1 → `"Attempt 1"`; round 3 com `withLimit` e `attempt_limit 5` → `"Attempt 3 of 5"`; round 3 com `withLimit` e `attempt_limit null` → `"Attempt 3"`.
  - `flattenSessions(DETAIL.runs)`: a última entrada é `run_tests` com `index 3, total 3`.
  - `resolveSelection(DETAIL.runs, null)` → key do `run_tests` running; com key existente → ela mesma; com `"nao-existe"` → a padrão; sem running (todas `completed`) → a última sessão; `resolveSelection([], null)` → `null`.
  - `windowCard`: selecionada `analyze_failure` (subscription, share 0.01) → `{label: "5-hour window", value: "1%", detail: "Claude subscription · resets <HH:MM>"}`; sessão `api_key` com custo 0.06 → `{label: "API key", value: "$0.06", detail: "No 5-hour window (paid per token)"}`; selecionada `run_tests` → igual à última sessão de IA antes dela na ordem da árvore; árvore sem janela nem api_key e `window_share [{provider: "claude", share: 0.12}]` → `{label: "5-hour window", value: "12%", detail: "Claude subscription"}`; nada → `{label: "5-hour window", value: "—", detail: "No window data"}`.
  - `isLive`: `DETAIL` → `true`; `state: "merged"` sem nada running → `false`; `state: "stopped"` com uma tentativa `running` → `true`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd frontend && npx vitest run src/pages/execution-detail/detail.test.ts`
Expected: FAIL (módulo `./detail` não existe).

- [ ] **Step 3: Implementar `types.ts`, `fixtures.ts` e `detail.ts`** com as assinaturas acima. `Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })` para o relógio.

- [ ] **Step 4: Rodar e ver passar** (mesmo comando). Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/execution-detail
git commit -m "feat: tipos e regras de exibição do detalhe da execução (PER-60)"
```

### Task 2: Dados ao vivo (`useExecutionDetail`, `useSessionDetail`, `useElapsed`)

**Files:**
- Create: `frontend/src/pages/execution-detail/useExecutionDetail.ts`
- Test: `frontend/src/pages/execution-detail/useExecutionDetail.test.tsx`

**Interfaces:**
- Consumes: `usePolling` (`api/usePolling`), `apiGet`, `ApiError`, `UnauthorizedError` (`api/client`), `useAuth().authEpoch`, `isLive` (Task 1).
- Produces:
  - `LIVE_POLL_MS = 5_000`, `IDLE_POLL_MS = 30_000`.
  - `useExecutionDetail(ref: string): { data: ExecutionDetailResponse | null; notFound: boolean; failed: boolean; reload: () => void }` — URL `/api/executions/${encodeURIComponent(ref)}`; intervalo `LIVE_POLL_MS` se o último `data` `isLive`, senão `IDLE_POLL_MS`; `data` marcado com o `ref` que o gerou (como `UsageLoadError`/`query` em `pages/usage/useUsageData.ts`), devolvido só se bate com o `ref` atual; `notFound` = erro atual é `ApiError` 404 (também em carga posterior, e então `data` vira `null`); `failed` = outro erro que não `UnauthorizedError`.
  - `useSessionDetail(key: string | null, intervalMs: number): SessionDetail | null` — `null` sem key, enquanto carrega ou com erro; nunca devolve sessão de outra key.
  - `useElapsed(seconds: number | null, running: boolean): number | null` — `running` soma o tempo decorrido desde a última mudança de `seconds` (relógio de `Date.now()` a cada 1 s, como `components/LiveTimer.tsx`); senão devolve `seconds`.

- [ ] **Step 1: Testes que falham** (padrão de `pages/usage/useUsageData.test.tsx`: `fetchMock` em `globalThis.fetch`, `vi.useFakeTimers({ shouldAdvanceTime: true })`, `AuthProvider` em volta):
  - `loads the detail by ref` — chama `/api/executions/COM-89` e devolve `DETAIL`.
  - `polls every 5 s while running and every 30 s otherwise` — com `DETAIL`, avançar `LIVE_POLL_MS` gera nova chamada; com `state: "merged"` e nada running, avançar `LIVE_POLL_MS` não chama e `IDLE_POLL_MS` chama.
  - `does not show the previous ref's data` — rerender com `ref` `COM-90` com a resposta pendente: `data` é `null`.
  - `flags 404 as notFound`, inclusive depois de uma carga boa (`data` `null`, `notFound` `true`).
  - `keeps data and flags failed on 500`; `401 does not flag failed`.
  - `useSessionDetail` — `null` com key `null` (sem fetch); com `"k1"` busca `/api/sessions/k1`; troca para `"k2"` com resposta pendente → `null`.
  - `useElapsed` — `running` com `seconds 10`: depois de 3 s, `13`; nova `seconds 20` → `20`; `running false` → devolve `seconds`.

- [ ] **Step 2: Rodar e ver falhar** — `cd frontend && npx vitest run src/pages/execution-detail/useExecutionDetail.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implementar** as três funções em `useExecutionDetail.ts`.

- [ ] **Step 4: Rodar e ver passar.** Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "feat: polling do detalhe e da sessão (PER-60)"`.

### Task 3: Cabeçalho e `Action bar`

**Files:**
- Create: `ExecutionHeader.tsx` + `.module.css`, `ActionBar.tsx` + `.module.css`
- Test: `ExecutionHeader.test.tsx`, `ActionBar.test.tsx`

**Interfaces:**
- Consumes: `StatusPill`, `pillState` (`components/StatusPill`), `ExternalLinkButton`, `Button` (`components/Button`), `formatDuration` (`components/format`), `formatStarted` (Task 1), `useElapsed` (Task 2).
- Produces:
  - `ExecutionHeader({ header, backTo }: { header: ExecutionHeaderData; backTo: string })`.
  - `ActionBar({ header, onStop, onAnswer, onApproveMerge }: { header: ExecutionHeaderData; onStop?: () => void; onAnswer?: () => void; onApproveMerge?: () => void })` — renderiza `null` sem botão.

Layout (Figma `117:4563`): linha 1 `← All issues` (`Link` para `backTo`); linha 2 identificador em tag mono, título `UI/24 Semi Bold`, `StatusPill` (com `attempt {n, limit}` quando `attempt` e `attempt_limit`), e à direita `Open in Linear ↗` (`links.linear`), botão da branch sem seta (`header.branch`, `href` `links.branch`; sem `links.branch` vira texto mono sem link), `Open in Temporal ↗` ghost (`links.temporal`); link sem URL não aparece. Linha 3 (meta, `UI/13`, separador ` · `): `project.name`, `type`, `Started <formatStarted(started_at)>`, `Running for <formatDuration(useElapsed(running_for_s, true))>` (só com `running_for_s` não nulo), `attempt N of L (asks you in Linear after L)` (só com `attempt` e `attempt_limit`); item `null` some.

Action bar: `waiting` + `question.merge_approval` → `Approve merge` (primary, se `onApproveMerge`); `waiting` sem merge → `Answer` (primary, se `onAnswer`); `running` ou `waiting` → `Stop` (danger, se `onStop`); `running` → `View diff` (link: `links.pr + "/files"` se `links.pr`, senão `links.compare`; sem os dois, não aparece); estado fora de `running`/`waiting` com `links.pr` → `View PR ↗`. Links abrem em nova aba (`target="_blank" rel="noopener noreferrer"`).

- [ ] **Step 1: Testes que falham**
  - Header com `DETAIL.header`: `getByRole("link", { name: "← All issues" })` com `href` `/executions?state=running` quando `backTo` é esse; textos `COM-89`, `Fix checkout timeout`, pill `Running · attempt 3/5`; links `Open in Linear ↗`, `factory/COM-89` (href `links.branch`) e `Open in Temporal ↗` com `target="_blank"`; meta contém `Commerce`, `Bug`, `Started Nov 26,`, `Running for 4m 32s`, `attempt 3 of 5 (asks you in Linear after 5)`.
  - `Running for` avança: com fake timers, depois de 3 s mostra `4m 35s`.
  - Header de issue merged sem `running_for_s`, `attempt` e `links.temporal`: não há `Running for`, `attempt` nem `Open in Temporal`; branch sem `links.branch` aparece como texto, sem link.
  - ActionBar running sem handlers: só `View diff` com `href` `links.compare`; com `links.pr` = `https://github.com/o/r/pull/7` → `https://github.com/o/r/pull/7/files`.
  - ActionBar running com `onStop`: `Stop` aparece antes de `View diff`; clicar chama `onStop`.
  - ActionBar waiting com `onAnswer` e `onStop`: `Answer`, `Stop`; waiting com `question.merge_approval: true` e `onApproveMerge`: `Approve merge` no lugar de `Answer`.
  - ActionBar merged com `links.pr`: só `View PR ↗`; failed sem PR: renderiza nada (`container` vazio).

- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/ExecutionHeader.test.tsx src/pages/execution-detail/ActionBar.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implementar** os dois componentes e o CSS conforme o Figma (`get_screenshot` de `117:4563` e `122:2334`).

- [ ] **Step 4: Rodar e ver passar.** Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "feat: cabeçalho e action bar do detalhe da execução (PER-60)"`.

### Task 4: Cards

**Files:**
- Create: `DetailCards.tsx` + `.module.css`
- Test: `DetailCards.test.tsx`

**Interfaces:**
- Consumes: `KpiCard` (`components/KpiCard`), `formatDuration`, `formatCost`, `formatTokens` (`components/format`), `formatStarted`, `providerName`, `windowCard` (Task 1), `useElapsed` (Task 2).
- Produces: `DetailCards({ data, selectedKey }: { data: ExecutionDetailResponse; selectedKey: string | null })`.

Cards em grade de 5 colunas iguais (Figma):
1. `Total time` / `formatDuration(useElapsed(total_time_s, isLive(data)))` / `since <formatStarted(header.started_at)>` (sem `started_at`, sem detalhe).
2. `Tokens` / `formatTokens(tokens.total, "compact")` / `<in> in · <output> out · <pct>% cache read` (compactos; `cache_read_pct` `null` tira a última parte).
3. `Estimated cost` / `formatCost(cost.cost_usd)` / `<N> AI sessions · 7 Claude, 1 Codex` (N = soma de `sessions_by_provider`, provedores em ordem decrescente de contagem com `providerName`; `1 AI session` no singular; N = 0 → sem detalhe).
4. `windowCard(cards, runs, selectedKey)`.
5. `Fix attempts` / `3 of 5` com `attempt_limit` do step `implement` de `header.steps` (sem limite: só o número) / `Asks you in Linear after 5` (só com limite).

- [ ] **Step 1: Testes que falham**
  - Com `DETAIL` e a sessão `analyze_failure` selecionada: `Total time` `4m 32s` e `since Nov 26, …`; `Tokens` `124.6K` e `93.5K in · 31.1K out · 61% cache read`; `Estimated cost` `$0.84` e `8 AI sessions · 7 Claude, 1 Codex`; `5-hour window` `1%`; `Fix attempts` `3 of 5` e `Asks you in Linear after 5`.
  - Com a sessão `api_key` selecionada: card `API key`, `$0.06`, `No 5-hour window (paid per token)`.
  - Tudo vazio (`total_time_s: null`, tokens zerados, `cost_usd: null`, `sessions_by_provider: {}`, `window_share: null`, `fix_attempts: 0`, `steps: []`, `runs: []`): valores `—`, `—`, `—`, `—`, `0`; nenhum texto contém `NaN`, `null` ou `undefined`.

- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/DetailCards.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar e ver passar.** Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "feat: cards do detalhe da execução (PER-60)"`.

### Task 5: Árvore "Runs & sessions"

**Files:**
- Create: `RunsTree.tsx` + `.module.css`, `ProviderLabel.tsx`, `icons/claude.svg`, `icons/codex.svg` (cópia de `pages/settings/icons/`)
- Test: `RunsTree.test.tsx`

**Interfaces:**
- Consumes: `TrackNode` (`components/TrackNode`), `stepTone` (`components/pipeline`), `STAGE_LABELS`, `formatDuration`, `formatTokens`, `formatElapsed` (`components/LiveTimer`), `attemptLabel`, `providerName` (Task 1), `useElapsed` (Task 2).
- Produces:
  - `ProviderLabel({ provider, iconOnly }: { provider: string | null; iconOnly?: boolean })` — ícone 12 px (`alt=""`) + nome; `iconOnly` mostra só o ícone com `aria-label` do nome.
  - `RunsTree({ steps, runs, selectedKey, onSelect }: { steps: PipelineStep[]; runs: TreeStage[]; selectedKey: string | null; onSelect: (key: string) => void })`.

Estrutura (Figma `117:4563`, painel esquerdo, título `Runs & sessions`): lista aninhada (`ul`/`li`).
- **Etapa:** bolinha 8 px com `data-tone={stepTone(status)}` (status do step; vazada quando `not_started`), nome (`STAGE_LABELS`), à direita `formatDuration(duration_s)` ou `—` sem nó em `runs`. Etapas: decisão 8 (a etapa `done` nunca tem nó, sempre `—`).
- **Tentativa** (quando não é o caso "uma só round 0", decisão 5): `button` com `aria-expanded`, chevron `›`/`⌄`, `attemptLabel(stage, attempt, isLast)`, ícones dos provedores das sessões de IA da tentativa (únicos, na ordem de aparição, `ProviderLabel iconOnly`); à direita `<duração> · <tokens compactos>`; tentativa `failed` prefixa `✕ ` e pinta de `--color-status-danger` (`data-status="failed"`). Abertura: decisão 6.
- **Sessão:** `button` com `aria-current={selected ? "true" : undefined}` e fundo `--color-bg-row` quando selecionada; bolinha pequena por status; activity em `Mono/13`; segunda linha: IA → `ProviderLabel`; `run_tests` → `<command ?? "test command"> · no AI` em `Mono/12`. À direita: duração (rodando: `formatElapsed(useElapsed(duration_s, true))`, como `0:31`; senão `formatDuration`) e, embaixo, tokens compactos (IA) ou `TrackNode status="running"` (anel azul) quando a sessão está `running`. Clique → `onSelect(key)`.

- [ ] **Step 1: Testes que falham**
  - Com `DETAIL`: etapas `Planning`, `Implementation`, `Review`, `Done`; Review e Done com `—`; `generate_plan` aparece direto sob Planning, sem botão de tentativa.
  - Tentativas de Implementation: botões `Implementation`, `Attempt 1`, `Attempt 2`, `Attempt 3 of 5`; as `failed` têm `✕` e `data-status="failed"`.
  - Com `selectedKey` = `run_tests`: só `Attempt 3 of 5` tem `aria-expanded="true"`; `analyze_failure`, `implement_fix`, `run_tests` visíveis; `run_tests` com `aria-current="true"`, `npm test · no AI` e o anel (`[data-node="running"]`).
  - Clicar em `Attempt 2` abre e mostra a sessão Codex com `Codex`; clicar nela chama `onSelect` com a key.
  - Trocar `selectedKey` (rerender) para uma sessão da round 1 abre `Attempt 1`.
  - `runs: []` e `steps: []` (Temporal fora, sem sessões): renderiza só o título e `No sessions yet`.
  - `run_tests` sem `command`: `test command · no AI`; sessão sem `tokens`: sem `NaN`/`undefined`.

- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/RunsTree.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implementar** e conferir com `get_screenshot` de `117:4563` e `117:4885` (tentativa aberta no meio).

- [ ] **Step 4: Rodar e ver passar.** Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "feat: árvore de etapas, tentativas e sessões (PER-60)"`.

### Task 6: Cabeçalho da sessão

**Files:**
- Create: `SessionHeader.tsx` + `.module.css`
- Test: `SessionHeader.test.tsx`

**Interfaces:**
- Consumes: `flattenSessions` entry (Task 1), `SessionDetail`, `ProviderLabel` (Task 5), `LiveTimer`, `formatElapsed` (`components/LiveTimer`), `formatCost`, `formatDuration`, `formatClock`, `formatShare`, `tokensLine`, `attemptLabel`, `providerName` (Task 1).
- Produces: `SessionHeader({ entry, detail }: { entry: ReturnType<typeof flattenSessions>[number]; detail: SessionDetail | null })` — campos da árvore vêm de `entry.session`; `skills`, `outputs` e `model` mais novos vêm de `detail` só quando `detail.key === entry.session.key`.

Layout (Figma `117:4563`, `117:4243`, `117:4885`):
- Linha 1 (`UI/13`, ` · `): `STAGE_LABELS[stage]`, `Attempt <round>` (omitido na round 0), `session <index> of <total>`.
- Linha 2: activity em `Mono/13`.
- À direita: `running` → `LiveTimer seconds={duration_s ?? 0}`; senão tag por status: `completed` "Completed" e `passed` "Passed" (success), `failed` "Failed" (danger), `stale` "No recent output" (attention), `timeout` "Timed out", `interrupted` "Interrupted" (neutral), outro → texto capitalizado neutral.
- Campos (rótulo `UI/12` neutro em cima, valor embaixo), IA: `Provider` (`ProviderLabel` + tag attention `failover from <providerName(failover_from)>` quando houver), `Model · skill` (`<model> · <skills…>` em mono; sem nada `—`), `Started` (`formatClock(started_at, true)` mono), `Duration`, `Tokens` (`tokensLine`), `Cost` (`formatCost(tokens?.cost_usd ?? null)`), `5h window` (decisão 12), `Result` (`outputs.join(", ")`, ou `—`).
- Campos, testes: `Provider` `None · test command`, `Command` (mono, `command ?? "—"`), `Started`, `Duration` (rodando: `0:31 · running` em `--color-status-running`), `Tokens` `— (no AI)`, `Cost` `—`, `5h window` `—`, `Result`: running → `Running` (running), `passed` → `Passed`, `failed` → primeira linha de `failure_summary`, senão `<failing_count> failing`, senão `Failed`.

- [ ] **Step 1: Testes que falham**
  - IA (`analyze_failure`, `detail = SESSION_AI`): `Implementation · Attempt 3 · session 1 of 3`, `analyze_failure`, `Completed`, `Claude`, `claude-opus-5-5 · systematic-debugging`, `41s`, `8.9K · 6.1K in · 2.8K out`, `$0.06`, `+1%`, `analysis.md, plan.md`.
  - Failover: sessão Codex com `failover_from: "claude"` → `Codex` e `failover from Claude`.
  - API key sem `window`: `5h window` = `n/a (API key)`.
  - `detail` de outra key: `Model · skill` mostra só o `model` do nó e `Result` `—` (não mostra outputs da sessão errada).
  - Testes rodando (`SESSION_TESTS`): `session 3 of 3`, `None · test command`, `npm test`, `— (no AI)`, `Running`, e o timer ao vivo (`0:31`).
  - Testes falhados com `failure_summary: "checkout.test.ts: timeout\nstack…"` → `Result` `checkout.test.ts: timeout`; só `failing_count: 2` → `2 failing`.
  - Sessão da round 0: linha 1 sem `Attempt`.

- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/SessionHeader.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar e ver passar.** Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "feat: cabeçalho da sessão selecionada (PER-60)"`.

### Task 7: Página, estados e docs

**Files:**
- Modify: `frontend/src/pages/execution-detail/ExecutionDetailPage.tsx` (substitui o provisório)
- Create: `ExecutionDetailPage.module.css`
- Test: `ExecutionDetailPage.test.tsx`
- Modify: `docs/architecture.md` (linha de `pages/` na estrutura do front: frase da tela de detalhe, depois da da Usage)

**Interfaces:**
- Consumes: tudo das Tasks 1–6; `Stepper` (`components/Stepper`), `Alert`, `EmptyState`, `Button`; `useParams`, `useSearchParams`, `useLocation`, `Link`.
- Produces: `ExecutionDetailPage()` (já roteada em `App.tsx` como `executions/:ref`; nada muda lá).

Comportamento:
- `ref` da rota; `?session=` → `resolveSelection(data.runs, param)`; `onSelect(key)` grava `session=key` com push, preservando os outros params.
- `backTo` = `location.state?.from` se for string começando com `/executions`, senão `/executions` (decisão 4).
- Carregando (`data` `null`, sem erro): esqueleto simples (blocos cinza no lugar de cabeçalho, cards e painéis; `aria-busy="true"`).
- `notFound`: `EmptyState` `Issue not found` / `No issue matches <ref>.` com `Link` `View all executions` para `/executions`.
- `failed` sem `data`: `Alert` danger `Couldn't load this execution` com `Button` `Retry` (`reload`); `failed` com `data`: o mesmo `Alert` acima do conteúdo, dados mantidos.
- `temporal_available: false`: decisão 13.
- Ordem: `ExecutionHeader`, `ActionBar` (sem handlers), `DetailCards`, `Stepper issue={header}`, e a grade de duas colunas (árvore ~288 px | painel da sessão com `SessionHeader`). Sem sessão selecionada, a coluna direita não aparece.
- `useSessionDetail(selected, isLive(data) ? LIVE_POLL_MS : IDLE_POLL_MS)`.

- [ ] **Step 1: Testes que falham** (padrão de `pages/overview/OverviewPage.test.tsx`: `MemoryRouter` com `Route path="/executions/:ref"`, `Sonda` de `useLocation`, `fetchMock` roteando por URL, fake timers):
  - `renders header, cards, stepper, tree and the running session by default` — `COM-89`, `$0.84`, `Runs & sessions`, cabeçalho da sessão `run_tests` (`None · test command`).
  - `selecting a session updates the URL and the session header` — clicar `analyze_failure` → sonda com `?session=<key>`, cabeçalho `Completed`, chamada a `/api/sessions/<key>`, card `1%`.
  - `opens the session from the URL` — entrada `/executions/COM-89?session=<key codex>` → `failover from Claude` e `Attempt 2` aberto.
  - `unknown session in the URL falls back to the default` — `?session=velha` → cabeçalho do `run_tests`.
  - `session header follows the tree node while the detail loads` — `/api/sessions/*` pendente: o cabeçalho já mostra activity e provider da árvore.
  - `refreshes while running` — segunda resposta com `running_for_s` maior e uma sessão nova na árvore; avançar `LIVE_POLL_MS` → sessão nova aparece.
  - `404 shows Issue not found with a link to Executions` — `href="/executions"`.
  - `back link keeps the Executions filters` — `initialEntries=[{ pathname: "/executions/COM-89", state: { from: "/executions?state=running" } }]` → link `← All issues` com esse `href`; `state.from: "https://x"` → `/executions`.
  - `keeps data and shows Retry when polling fails`; `401 does not show the Alert`.
  - `Temporal down` — `temporal_available: false`, `state: null`, `steps: []`, `runs: []` → `Temporal is unreachable`, cards com `—`, `No sessions yet`, sem painel de sessão.
  - `does not show the previous ref's data` — navegar de COM-89 para COM-90 com a resposta pendente: esqueleto, não `Fix checkout timeout`.

- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/ExecutionDetailPage.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implementar a página e o CSS**; conferir as três telas do Figma com `get_screenshot` lado a lado com o app (`npm run dev -- --port 5160`, se houver backend; senão pelos testes e pela leitura do CSS).

- [ ] **Step 4: Rodar e ver passar.** Expected: PASS.

- [ ] **Step 5: Atualizar `docs/architecture.md`**: na frase de `pages/`, depois da Usage: "O detalhe da execução (PER-60) lê `/api/executions/{ref}` e a sessão selecionada em `/api/sessions/{key}` a cada 5 s enquanto a issue roda, espera ou está na fila (30 s nos outros estados); a sessão fica em `?session=` (padrão: a que roda, senão a última); o card 5h segue a sessão selecionada (PER-31, decisão 5); "← All issues" volta para `location.state.from`; Stop, Answer e Approve merge só aparecem quando a PER-62 ligar os handlers do `ActionBar`."

- [ ] **Step 6: Verificação final**

Run: `cd frontend && npm test && npm run typecheck && npm run build`
Expected: todos os testes passam, `tsc` sem erro, build ok.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/pages/execution-detail docs/architecture.md
git commit -m "feat: tela de detalhe da execução (PER-60)"
```
