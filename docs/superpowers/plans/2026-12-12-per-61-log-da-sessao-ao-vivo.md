# PER-61 · Log da sessão ao vivo (filtro, pausa, copiar e baixar): plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pôr abaixo do cabeçalho da sessão selecionada, no detalhe da execução, o painel "Logs": linhas ao vivo por polling com cursor, abas por nível com contagem, busca, Pause/Resume, Auto-scroll, Copy e Download.

**Architecture:** Só front, em `frontend/src/pages/execution-detail/`. O hook `useSessionLog` pagina `GET /api/sessions/{key}/log?cursor=` (um pedido por vez; o cursor só avança com resposta boa; página cheia busca de novo na hora; para em `done`). Regras de exibição (aba de cada nível, contagens, filtro, texto copiado) são funções puras em `log.ts`. `SessionLog` guarda o estado do cliente (aba, busca, pausa, auto-scroll) e compõe `LogToolbar` e `LogLines`. O backend já entrega tudo (PER-28, PER-29); nada muda em `src/`.

**Tech Stack:** React 19, TypeScript, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** [PER-61](https://linear.app/joao-vitor-zanardo/issue/PER-61) (seções Especificação, Critérios de aceite e APIs) + `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` + `docs/architecture.md` (bloco da API de leitura, rotas `/log` e `/log/download`, linhas ~938-940). Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`; log pausado `141:4001` (painel `141:4203`), testes ao vivo `117:4199` (painel `117:4454`, controles `136:2919`), sessão de IA concluída `117:4519`. Conferir as três telas com `get_screenshot` antes de fechar cada task visual (memória "seguir o Figma").

## Global Constraints

- Contrato da API (não mudar): `GET /api/sessions/{key}/log?cursor=N` → `{ lines: {ts, level, text}[], next_cursor: number, done: boolean }`; até 2000 linhas por página; `ts` ISO UTC com ms; linhas já redigidas e cortadas em 500 caracteres. Sessão sem `log_path` → `{lines: [], next_cursor: 0, done: true}`. 404 com `detail` "log não encontrado" ou "sessão não encontrada". Download: `GET /api/sessions/{key}/log/download` (JSONL bruto, `Content-Disposition`).
- Textos exatos (Figma/issue): "Logs", "All N" / "Info N" / "Error N", placeholder "Filter logs…", "❚❚ Pause", "Resume", "Paused · N new lines", "Auto-scroll", "Copy", "Download ⤓", "No log lines yet.", "No log recorded for this session.".
- Tokens: `--font-mono-12-regular` (linhas e timer), `--font-ui-12-medium` (Logs, abas, Copy, Download), `--font-ui-12-regular` (busca, Paused), `--font-ui-13-regular` (Auto-scroll), `--color-text-muted` (hora, placeholder), `--color-status-success` (INFO), `--color-status-attention` (WARN, texto do Paused), `--color-status-danger` (ERROR, "Error N" com N > 0), `--color-status-running` (RUN), `--color-brand-selected` (aba ativa), `--color-bg-raised` (fundo do Paused), `--color-bg-canvas` (fundo do painel), `--color-border-divider` (linha sob a barra). Só `var(--…)`: hex solto quebra `tokens.test.ts`.
- Medidas do Figma: barra com padding 10/18 e gap 10; abas em caixa com borda `--color-border-default`, raio 6, padding 2, gap 2, aba com padding 4/10 e raio 4; busca padding 6/10, raio 6; lista com padding 12/18 e gap 9 entre linhas; colunas da linha 74 px (hora) | 50 px (nível) | resto (mensagem).
- O front não remonta o log bruto nem aplica redação: mostra `text` como veio. O Download é a rota do backend, nunca um arquivo montado no browser.
- Sem SSE/WebSocket: polling com cursor (CLAUDE.md, "Ao vivo").
- Uma tela não importa de outra; tudo novo fica em `pages/execution-detail/`. Reusar de `components/`: `Button`, `LiveTimer`, `LiveDot`, `Alert`, `useToast`. Não mexer em `components/`, `api/`, `shell/` nem em `pages/settings/` (a PER-69 roda em paralelo lá).
- UI em inglês; comentários, nomes de teste, docs e commits em português. Commits `feat: … (PER-61)` / `docs: … (PER-61)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Durante as tasks: `cd frontend && npx vitest run src/pages/execution-detail`. No fim: `npm test` e `npm run typecheck`. Vite, se precisar, na porta 5161.
- Caminhos a partir de `/home/joaov/projects/sf-wt/per-61`.

## Review Focus

1. **Troca de sessão com página do log em voo:** linhas da sessão A não podem entrar na lista da sessão B, nem o cursor de A ser usado em B. Teste na Task 2 (`ignora a resposta de outra key`).
2. **Sessão termina no meio do polling (`.jsonl` vira `.gz`):** as linhas já mostradas ficam, as novas chegam sem repetir, timer/Pause/Auto-scroll somem e o polling para, sem recarregar a página. Testes nas Tasks 2 (`para em done e mantém as linhas`) e 5 (`ao terminar, some o Pause e a lista continua`).
3. **Erro transitório com lista carregada:** mantém as linhas, mostra o Alert com Retry, e o Retry continua do mesmo cursor (sem duplicar). Testes nas Tasks 2 (`erro guarda o cursor e o retry continua dele`) e 4.
4. **Log grande / sessão antiga terminada:** página cheia (2000) busca a próxima na hora até `done`; não espera o intervalo. Teste na Task 2 (`página cheia busca a próxima sem esperar`).
5. **Pausado quando a sessão termina:** a pausa sai sozinha e as linhas guardadas aparecem (não fica "Paused" sem botão de Resume visível). Teste na Task 4 (`done com pausa solta a pausa`).

## Decisões para revisão

Ninguém acompanhou o brainstorming; estas foram tomadas pelo agente a partir do Figma, da issue, da PER-73 e do código. As quatro primeiras são as que mais pedem revisão.

1. **Abas e níveis (pendência da PER-73):** só as três abas do Figma. `ERROR` → aba Error; `INFO`, `RUN`, `WARN` e nível desconhecido → aba Info. Assim All = Info + Error sempre ("as contagens batem"). WARN hoje é "Session interrupted" e "… N lines omitted", que não são erro. A regra fica numa função (`tabOf`) para trocar fácil se o usuário preferir WARN em Error.
2. **Pause também desliga o Auto-scroll** (no Figma pausado o checkbox está desmarcado) e o Resume religa e rola até o fim. Pausado, o polling continua e só conta: a lista mostra as linhas que havia no momento da pausa.
3. **Contagens das abas** contam as linhas exibidas (congeladas, se pausado) e **ignoram a busca**; a busca filtra só a lista. Busca: substring sem diferenciar maiúsculas, só em `text`.
4. **Polling do log a cada 2 s** (`LOG_POLL_MS = 2000`), separado dos 5 s do detalhe: o log precisa parecer ao vivo. Para em `done`.
5. **Controles ao vivo** (timer, Pause/Resume, Auto-scroll) aparecem quando a primeira página já chegou e `done` é falso; o critério é o `done` do log, não o status da sessão (o backend já marca `done` em log parado há mais de 10 min). O timer usa `duration_s` do detalhe da sessão (ou da árvore enquanto o detalhe carrega).
6. **Estados vazios:** `has_log === false` na árvore → "No log recorded for this session." sem chamar a API (e sem Copy/Download). Com log e zero linhas → "No log lines yet.". Filtro sem resultado → "No lines match." (texto do agente, não está no Figma).
7. **Erro:** `Alert` `danger` "Couldn't load the log" / "The factory API didn't respond." com `Button` small "Retry", acima da lista, mantendo as linhas. 404 também cai aqui. 401 não mostra Alert (o `AuthNotice` da casca cuida) e o polling volta quando `authEpoch` muda.
8. **Copy** copia as linhas visíveis (aba + busca + pausa), uma por linha, como `HH:MM:SS LEVEL text` (hora local, 24 h, mesma de `formatClock(ts, true)`). Toast `saved` "Copied N lines" ("Copied 1 line"); falha → toast `error` "Couldn't copy". Copy fica desabilitado sem linha visível.
9. **Download** é um `<a href=".../log/download" download>` (cookie same-origin, o browser usa o nome do `Content-Disposition`); não passa por `fetch`.
10. **Linha RUN com `LiveDot`:** só a última linha exibida, se o nível for RUN e o log não estiver `done` (Figma `141:4253`).
11. **Mensagem longa quebra linha** (`white-space: pre-wrap; overflow-wrap: anywhere`) em vez de cortar: o backend já limita a 500 caracteres e cortar esconderia conteúdo. Espaços seguidos são mantidos (o mock tem `PASS  cart/...`).
12. **Altura da lista fixa em 540 px** com rolagem interna (Figma: painel de 590 px menos a barra de 51 px). Sem virtualização: um log de dezenas de milhares de linhas fica todo no DOM; se pesar, virtualizar numa issue à parte.
13. **Trocar de sessão zera aba, busca e pausa** (o componente recebe `key={sessionKey}`).
14. **Rolar para cima desliga o Auto-scroll** quando a distância até o fim passa de 24 px; marcar o checkbox de novo rola até o fim. O checkbox é um `<input type="checkbox">` real, com o visual do Figma (caixa 14 px `--color-text-primary`, ✓ em `--color-bg-surface` quando marcado).
15. **"Error N" em vermelho só com N > 0** (os dois mocks divergem: pausado vermelho com 0, concluído cinza com 0).

## Estrutura de arquivos

Tudo em `frontend/src/pages/execution-detail/`:

| Arquivo | Responsabilidade |
|---|---|
| `types.ts` (modificar) | `LogLine`, `LogPage` |
| `fixtures.ts` (modificar) | `LOG_LINES_TESTS` (as 7 linhas do mock pausado, a última RUN) e `LOG_LINES_AI` (as 12 do mock concluído) |
| `log.ts` + `log.test.ts` | funções puras: aba do nível, contagens, filtro, tom do nível, texto copiado |
| `useSessionLog.ts` + `useSessionLog.test.tsx` | polling do log com cursor |
| `LogLines.tsx` + `.module.css` + `.test.tsx` | lista de linhas, estados vazios, auto-scroll |
| `LogToolbar.tsx` + `.module.css` + `.test.tsx` | barra: abas, busca, controles ao vivo, Copy, Download |
| `SessionLog.tsx` + `.module.css` + `.test.tsx` | estado do cliente; junta hook, barra, lista, Alert e toast |
| `ExecutionDetailPage.tsx` (+ `.module.css`, `.test.tsx`) (modificar) | monta `SessionLog` sob `SessionHeader` |

---

### Task 1: Tipos, fixtures e regras puras (`log.ts`)

**Files:**
- Modify: `frontend/src/pages/execution-detail/types.ts`, `frontend/src/pages/execution-detail/fixtures.ts`
- Create: `frontend/src/pages/execution-detail/log.ts`, `frontend/src/pages/execution-detail/log.test.ts`

**Interfaces:**
- Produces:
  - `type LogLine = { ts: string; level: string; text: string }`; `type LogPage = { lines: LogLine[]; next_cursor: number; done: boolean }`
  - `type LogTab = "all" | "info" | "error"`
  - `tabOf(level: string): "info" | "error"`
  - `countByTab(lines: LogLine[]): Record<LogTab, number>`
  - `filterLines(lines: LogLine[], tab: LogTab, query: string): LogLine[]`
  - `levelTone(level: string): "success" | "attention" | "danger" | "running" | "neutral"` (INFO, WARN, ERROR, RUN, outro)
  - `formatLogLine(line: LogLine): string` e `linesToText(lines: LogLine[]): string` (join `"\n"`)
  - `LOG_LINES_TESTS: LogLine[]`, `LOG_LINES_AI: LogLine[]` em `fixtures.ts` (ts em `2026-11-26T14:31:09.000+00:00` etc.; os testes rodam com `TZ=UTC`)

- [ ] **Step 1: Escrever os testes em `log.test.ts`**

```ts
it("ERROR vai para error; INFO, RUN, WARN e desconhecido para info", () => {
  expect(tabOf("ERROR")).toBe("error");
  for (const l of ["INFO", "RUN", "WARN", "DEBUG"]) expect(tabOf(l)).toBe("info");
});
it("contagens: all = info + error", () => {
  const lines = [l("INFO"), l("WARN"), l("RUN"), l("ERROR")];
  expect(countByTab(lines)).toEqual({ all: 4, info: 3, error: 1 });
});
it("filtra por aba e por texto sem diferenciar maiúsculas, ignorando espaços nas pontas", () => {
  expect(filterLines(LOG_LINES_TESTS, "all", "  PAYMENTS ").map((x) => x.text)).toEqual([
    "PASS  payments/gateway.test.ts (9 tests) 2.1s",
    "PASS  payments/refund.test.ts (6 tests) 0.8s",
  ]);
  expect(filterLines(LOG_LINES_TESTS, "error", "")).toEqual([]);
});
it("formata a linha copiada com a hora local de 24 h", () => {
  expect(formatLogLine({ ts: "2026-11-26T14:30:09.000+00:00", level: "INFO", text: "Sandbox created (template claude)." }))
    .toBe("14:30:09 INFO Sandbox created (template claude).");
});
it("tom de cada nível", () => {
  expect(["INFO", "WARN", "ERROR", "RUN", "X"].map(levelTone)).toEqual(["success", "attention", "danger", "running", "neutral"]);
});
```

- [ ] **Step 2: Rodar e ver falhar** — `cd frontend && npx vitest run src/pages/execution-detail/log.test.ts` → FAIL (módulo não existe).
- [ ] **Step 3: Implementar tipos, fixtures e `log.ts`.** `formatLogLine` usa `formatClock(ts, true)` de `detail.ts`. Fixtures com os textos exatos dos mocks `141:4228` e `117:4519`.
- [ ] **Step 4: Rodar e ver passar** — mesmo comando → PASS.
- [ ] **Step 5: Commit** — `git add frontend/src/pages/execution-detail/{types,fixtures,log,log.test}.ts && git commit -m "feat: regras do log da sessão (abas, filtro, cópia) (PER-61)"`.

### Task 2: Polling com cursor (`useSessionLog`)

**Files:**
- Create: `frontend/src/pages/execution-detail/useSessionLog.ts`, `frontend/src/pages/execution-detail/useSessionLog.test.tsx`

**Interfaces:**
- Consumes: `LogLine`, `LogPage` (Task 1); `apiGet`, `UnauthorizedError` de `api/client`; `useAuth().authEpoch`.
- Produces: `export const LOG_POLL_MS = 2_000; export const LOG_PAGE_LINES = 2_000;` e
  `useSessionLog(key: string | null, enabled: boolean): { lines: LogLine[]; done: boolean; loaded: boolean; failed: boolean; retry: () => void }`
  - `loaded`: a primeira página da key atual chegou. `enabled = false` (sessão sem log) ou `key = null` → nada é buscado e devolve `{lines: [], done: true, loaded: true, failed: false}`.

Algoritmo (não usar `usePolling`: ele refaz a mesma chamada, aqui o cursor muda a cada resposta):
1. Estado por key; trocar a key (ou `authEpoch`) aborta o pedido em voo, cancela o timer e zera linhas e cursor (no `authEpoch`, mantém linhas e cursor e só retoma).
2. Um pedido por vez: `apiGet<LogPage>(`/api/sessions/${encodeURIComponent(key)}/log?cursor=${cursor}`, signal)`.
3. Sucesso: anexa `page.lines`, `cursor = page.next_cursor`, `failed = false`, `loaded = true`. Se `page.done` → `done = true` e para. Senão, se `page.lines.length >= LOG_PAGE_LINES` → próximo pedido já; senão → `setTimeout(LOG_POLL_MS)`.
4. Erro: `UnauthorizedError` → para sem `failed`; outro → `failed = true` e para. `retry()` refaz o pedido a partir do mesmo cursor.
5. Resposta de pedido abortado ou de outra key é descartada.

- [ ] **Step 1: Escrever os testes** (fetch mockado como em `ExecutionDetailPage.test.tsx`; `renderHook` dentro de `AuthProvider`; `vi.useFakeTimers({ shouldAdvanceTime: true })` onde houver intervalo):
  - `busca do cursor 0 e depois do next_cursor, sem repetir linha` — 1ª resposta 3 linhas `next_cursor: 120`, 2ª 2 linhas `next_cursor: 200`; depois de `LOG_POLL_MS`, a 2ª URL termina em `?cursor=120` e `lines` tem 5 itens na ordem.
  - `para em done e mantém as linhas` — 2ª resposta `done: true` com 1 linha; `done === true`, 4 linhas, e após `3 * LOG_POLL_MS` nenhuma chamada nova.
  - `página cheia busca a próxima sem esperar` — 1ª resposta com 2000 linhas e `done: false`; a 2ª chamada acontece sem avançar o relógio.
  - `erro guarda o cursor e o retry continua dele` — 1ª ok (`next_cursor: 50`), 2ª 500; `failed === true`, linhas mantidas, sem chamada nova após `3 * LOG_POLL_MS`; `retry()` chama `?cursor=50` e `failed` volta a `false`.
  - `ignora a resposta de outra key` — a resposta da key A fica pendente, `rerender` com B, resolve A: `lines` só tem as linhas de B e a 1ª chamada de B usa `?cursor=0`.
  - `sem log não chama a API` — `enabled = false` → zero chamadas, `{lines: [], done: true, loaded: true}`.
  - `401 para sem failed` — resposta 401 → `failed === false`, sem chamada nova.
- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/useSessionLog.test.tsx` → FAIL.
- [ ] **Step 3: Implementar `useSessionLog`** conforme o algoritmo acima.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `feat: polling do log da sessão com cursor (PER-61)`.

### Task 3: Lista de linhas (`LogLines`)

**Files:**
- Create: `frontend/src/pages/execution-detail/LogLines.tsx`, `LogLines.module.css`, `LogLines.test.tsx`

**Interfaces:**
- Consumes: `LogLine`, `levelTone`, `formatClock`; `LiveDot`.
- Produces: `LogLines({ lines, empty, live, autoScroll, onUserScrollUp }: { lines: LogLine[]; empty: string | null; live: boolean; autoScroll: boolean; onUserScrollUp: () => void })`
  - `empty` não nulo → mostra só esse texto (`--font-ui-12-regular`, `--color-text-muted`) no lugar da lista.
  - Contêiner `role="log"` `aria-label="Session log"` com altura 540 px e `overflow-y: auto`; cada linha em grade 74 px | 50 px | 1fr, `--font-mono-12-regular`; hora `--color-text-muted`; nível com `data-tone={levelTone(level)}`; mensagem `--color-text-primary`, `white-space: pre-wrap; overflow-wrap: anywhere`.
  - `live && última linha é RUN` → `LiveDot` depois da mensagem.
  - `autoScroll` → num `useLayoutEffect` sobre `lines.length` e `autoScroll`, `scrollTop = scrollHeight`. No `onScroll`, se `scrollHeight - scrollTop - clientHeight > 24` chama `onUserScrollUp()`.

- [ ] **Step 1: Escrever os testes:**
  - `mostra hora, nível e mensagem de cada linha` — com `LOG_LINES_TESTS`: `getByText("14:31:09")`, 6× `INFO`, `getByText("RUN")` com `data-tone="running"`, `getByText("PASS  cart/cart.test.ts (12 tests) 1.2s")` (espaços mantidos).
  - `LiveDot só na última linha RUN ao vivo` — `live` → `getAllByTestId("live-dot")` tem 1; `live={false}` → nenhum.
  - `estado vazio substitui a lista` — `empty="No log lines yet."` → texto visível e sem `role="log"` com linhas.
  - `rola até o fim com auto-scroll` — mock de `scrollHeight` (via `Object.defineProperty` no elemento `role="log"`) = 1000; `rerender` com uma linha a mais → `scrollTop === 1000`; com `autoScroll={false}` não muda.
  - `rolar para cima avisa` — `scrollHeight` 1000, `clientHeight` 540, `scrollTop` 100, `fireEvent.scroll` → `onUserScrollUp` chamado; `scrollTop` 450 → não chamado.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar `LogLines` e o CSS** com as medidas e tokens das Global Constraints.
- [ ] **Step 4: Rodar e ver passar.**
- [ ] **Step 5: Commit** — `feat: lista de linhas do log (PER-61)`.

### Task 4: Barra do log (`LogToolbar`) e estado do painel (`SessionLog`)

**Files:**
- Create: `frontend/src/pages/execution-detail/LogToolbar.tsx`, `LogToolbar.module.css`, `LogToolbar.test.tsx`, `SessionLog.tsx`, `SessionLog.module.css`, `SessionLog.test.tsx`

**Interfaces:**
- Consumes: Tasks 1-3; `Button`, `LiveTimer`, `Alert`, `useToast`.
- Produces:
  - `LogToolbar(props: { tab: LogTab; counts: Record<LogTab, number>; onTab: (t: LogTab) => void; query: string; onQuery: (q: string) => void; live: { seconds: number; paused: boolean; newLines: number; autoScroll: boolean; onPause: () => void; onResume: () => void; onAutoScroll: (on: boolean) => void } | null; canCopy: boolean; onCopy: () => void; downloadHref: string | null })`
    - Abas: `<button aria-pressed>` "All N"/"Info N"/"Error N" num grupo `role="group"` `aria-label="Log level"`; ativa com `--color-brand-selected` e `--color-text-primary`; "Error N" com `data-alert` quando N > 0.
    - Busca: `<input type="search" aria-label="Filter logs" placeholder="Filter logs…">`, largura `flex: 0 1 200px; min-width: 140px`, depois de um espaçador `flex: 1`.
    - `live` não nulo e não pausado: `LiveTimer seconds`, `Button size="small"` "❚❚ Pause", checkbox "Auto-scroll". Pausado: chip "Paused · N new lines" (`--color-bg-raised`, `--color-status-attention`), `Button size="small"` "Resume", checkbox. `live` nulo: nada disso.
    - "Copy" (`<button>` texto, `disabled={!canCopy}`) e "Download ⤓" (`<a href download>`, só com `downloadHref`).
  - `SessionLog({ sessionKey, hasLog, durationS }: { sessionKey: string; hasLog: boolean; durationS: number | null })`
    - Estado: `tab` (`"all"`), `query` (`""`), `frozen: number | null` (tamanho da lista ao pausar; `null` = não pausado), `autoScroll` (`true`).
    - `shown = frozen == null ? lines : lines.slice(0, frozen)`; `visible = filterLines(shown, tab, query)`; `counts = countByTab(shown)`; `newLines = lines.length - (frozen ?? lines.length)`.
    - `live = loaded && !done ? {...} : null`; Pause → `frozen = lines.length`, `autoScroll = false`; Resume → `frozen = null`, `autoScroll = true`. Efeito: `done` com `frozen != null` → `frozen = null`.
    - `empty`: `!hasLog` → "No log recorded for this session."; `loaded && lines.length === 0` → "No log lines yet."; `shown.length > 0 && visible.length === 0` → "No lines match."; senão `null`.
    - Copy: `navigator.clipboard.writeText(linesToText(visible))` → toast `{kind: "saved", message: n === 1 ? "Copied 1 line" : `Copied ${n} lines`}`; catch → `{kind: "error", message: "Couldn't copy"}`.
    - `downloadHref = hasLog ? `/api/sessions/${encodeURIComponent(sessionKey)}/log/download` : null`; sem log, `canCopy = false`.
    - `failed` → `Alert` (Decisão 7) entre a barra e a lista, com `Retry` chamando `retry`.
    - Raiz: `<section aria-label="Logs">`, fundo `--color-bg-canvas`, linha de 1 px `--color-border-divider` sob a barra.

- [ ] **Step 1: Escrever os testes de `LogToolbar`:**
  - `abas mostram as contagens e marcam a ativa` — `counts {all: 7, info: 7, error: 0}` → botões "All 7" (`aria-pressed="true"`), "Info 7", "Error 0"; clicar "Info 7" chama `onTab("info")`.
  - `ao vivo mostra timer, Pause e Auto-scroll marcado` — `getByRole("button", {name: "❚❚ Pause"})`, `getByRole("checkbox", {name: "Auto-scroll"})` marcado, `getByTestId("live-dot")`.
  - `pausado mostra a contagem e Resume` — `paused: true, newLines: 14` → `getByText("Paused · 14 new lines")`, botão "Resume", sem "❚❚ Pause".
  - `concluída não tem timer, Pause nem Auto-scroll` — `live={null}` → nenhum dos três.
  - `Download aponta para a rota e Copy respeita canCopy` — `getByRole("link", {name: "Download ⤓"})` com `href="/api/sessions/s-1/log/download"` e atributo `download`; `canCopy={false}` → "Copy" desabilitado.
- [ ] **Step 2: Escrever os testes de `SessionLog`** (dentro de `AuthProvider` + `ToastProvider`; fetch mockado; `navigator.clipboard.writeText` com `vi.fn`):
  - `linhas chegam ao vivo e as abas contam` — 1ª página 6 linhas INFO, 2ª 1 RUN + 1 ERROR → "All 8", "Info 7", "Error 1".
  - `busca filtra a lista e não as contagens` — digitar "refund" → uma linha visível; "All 7" continua.
  - `Pause congela e conta; Resume mostra tudo` — Pause, próxima página traz 14 linhas → "Paused · 14 new lines", a lista continua com as linhas de antes; Resume → as 14 aparecem e o checkbox "Auto-scroll" fica marcado.
  - `done com pausa solta a pausa` — pausado, página com `done: true` e 2 linhas → sem "Paused", as 2 visíveis, sem botão "Resume".
  - `Copy copia o visível e mostra o toast` — aba Info + busca "payments" → `writeText` com as 2 linhas formatadas unidas por `\n`; toast "Copied 2 lines".
  - `sem log mostra o aviso e não busca` — `hasLog={false}` → "No log recorded for this session.", zero chamadas a `/log`, sem link Download.
  - `log vazio` — `{lines: [], next_cursor: 0, done: false}` → "No log lines yet.".
  - `erro mostra Alert, mantém as linhas e Retry continua` — 1ª ok, 2ª 500 → `getByRole("alert")` com "Couldn't load the log", linhas ainda lá; clicar "Retry" → nova chamada com o mesmo cursor.
  - `rolar para cima desmarca o Auto-scroll` — `fireEvent.scroll` longe do fim → checkbox desmarcado.
- [ ] **Step 3: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/LogToolbar.test.tsx src/pages/execution-detail/SessionLog.test.tsx`.
- [ ] **Step 4: Implementar `LogToolbar`, `SessionLog` e os CSS** (medidas e tokens das Global Constraints; checkbox conforme Decisão 14).
- [ ] **Step 5: Rodar e ver passar.**
- [ ] **Step 6: Commit** — `feat: barra do log com abas, busca, pausa, copiar e baixar (PER-61)`.

### Task 5: Página, conferência com o Figma e docs

**Files:**
- Modify: `frontend/src/pages/execution-detail/ExecutionDetailPage.tsx`, `ExecutionDetailPage.module.css`, `ExecutionDetailPage.test.tsx`, `docs/architecture.md`

**Interfaces:**
- Consumes: `SessionLog` (Task 4).

- [ ] **Step 1: Ajustar `ExecutionDetailPage.test.tsx`:** envolver `montar` com `ToastProvider` (de `components/Toast`); no `fetchMock`, rotear `path.includes("/log?")` antes de `/api/sessions/` para uma função `logDe(key, cursor)` que por padrão devolve `{lines: [], next_cursor: 0, done: true}` (os testes atuais continuam iguais).
- [ ] **Step 2: Escrever os testes novos:**
  - `mostra o log da sessão selecionada` — sessão de testes rodando por padrão, `logDe` devolve `LOG_LINES_TESTS` com `done: false` → `findByText("Running test_command from .factory.toml: npm test")` e `getByRole("button", {name: "❚❚ Pause"})`.
  - `ao terminar, some o Pause e a lista continua` — 1ª página `done: false`, 2ª `done: true` com mais 1 linha → depois de `LOG_POLL_MS`, as 8 linhas visíveis e sem "❚❚ Pause".
  - `trocar de sessão troca o log` — clicar `analyze_failure` → a próxima chamada `/log` é da key `s-impl-3a` com `?cursor=0` e nenhuma linha da sessão anterior fica visível.
  - `sessão sem log` — nó com `has_log: false` → "No log recorded for this session.".
- [ ] **Step 3: Rodar e ver falhar** — `npx vitest run src/pages/execution-detail/ExecutionDetailPage.test.tsx`.
- [ ] **Step 4: Montar `<SessionLog key={entry.session.key} sessionKey={entry.session.key} hasLog={entry.session.has_log} durationS={(sessionDetail?.key === entry.session.key ? sessionDetail.duration_s : null) ?? entry.session.duration_s} />`** logo depois de `SessionHeader`, dentro de `.sessionPanel` (que passa a `display: flex; flex-direction: column`).
- [ ] **Step 5: Rodar e ver passar**, depois `npx vitest run src/pages/execution-detail`.
- [ ] **Step 6: Conferir com o Figma:** subir o Vite (porta 5161) com o backend ou com fetch mockado e comparar com `get_screenshot` de `141:4001`, `117:4199` e `117:4519` (barra, espaçamentos, cores dos níveis, chip Paused, checkbox). Corrigir as diferenças dentro do escopo.
- [ ] **Step 7: Docs:** em `docs/architecture.md`, na árvore `frontend/src/`, nova linha de comentário logo depois da de `project-detail/` (não editar a linha longa de `pages/`, que a PER-69 também toca):
  `    # \`execution-detail/\` (PER-61): log da sessão em \`SessionLog\`: \`useSessionLog\` pagina \`/api/sessions/{key}/log?cursor=\` a cada 2 s (página cheia busca de novo na hora; para em \`done\`, que já cobre a troca para o \`.gz\`); abas (ERROR → Error; INFO, RUN, WARN → Info), busca, Pause e Copy ficam no cliente; Download é o link de \`/log/download\``. README não muda (nenhum comando novo).
- [ ] **Step 8: Verificação final** — `cd frontend && npm test && npm run typecheck` → tudo verde.
- [ ] **Step 9: Commit** — `git add frontend/src/pages/execution-detail docs/architecture.md && git commit -m "feat: log da sessão no detalhe da execução (PER-61)"`.
