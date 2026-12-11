# Tela Executions (PER-59) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a página provisória de `/executions` pela lista de issues da fábrica (filtros, período, ordenação e paginação na URL) com a linha expandida nos seis estados.

**Architecture:** Só front; `GET /api/executions` já entrega linha + campos expandidos (PER-29). `ExecutionsPage` faz polling da rota com a query de `useFilterParams` (+ `sort`, `page_size`), e desenha uma tabela própria (`ExecutionsTable`) com a `Issue row` "calma" e a linha expandida, que reusa `Stepper`, `StateBlock`, `MetaLine`, `StageProgress`, `StatusLine`. Um componente base novo, `Disclosure`, vai para `components/`; o resto fica em `frontend/src/pages/executions/`.

**Tech Stack:** React 19, react-router 8, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** [PER-59](https://linear.app/joao-vitor-zanardo/issue/PER-59/gui-tela-executions-lista-de-issues-e-linha-expandida) (épica PER-11). Figma `eLOI66VDQzsrco0jfPR90Q`: tela `197:4839` (conteúdo `197:4841`, header `214:5706`), linha expandida nos seis estados `214:5120`, `Issue row` calma `196:4929`, `Disclosure` `206:5132`. Antes de cada componente visual, carregar a skill `/figma-design-to-code` e ler o nó com `get_design_context` (memória: seguir o Figma, conferir as telas e não só o kit).

## Global Constraints

- Worktree `/home/joaov/projects/sf-wt/per-59`, branch `feat/per-59-tela-executions`; caminhos absolutos; não criar outro worktree.
- PER-60 e PER-64 rodam em paralelo: criar/alterar só `frontend/src/pages/executions/`, o arquivo novo `frontend/src/components/Disclosure.{tsx,module.css,test.tsx}` e a frase da Task 4 em `docs/architecture.md`. Não alterar outros arquivos de `components/`, `shell/`, `api/`, `ComponentGallery` nem o back.
- Textos da UI em inglês, exatamente como na spec; comentários, docs e commits em português. Nenhum hex fora de `tokens.css` (há teste); cores só pelos tokens `color/status/*`, números em `Numeric/13 Medium`, identificador e branch em `Mono/12 Regular`.
- Não aparece o rodapé "Illustrative data · …".
- Vite em porta livre (`npm run dev -- --port 5159 --strictPort`) para conferir a tela.
- Durante a task, rodar só o teste afetado (`cd frontend && npx vitest run <arquivo>`); no fim, `npm test` e `npm run build` no `frontend/`. Back não muda: não rodar a suíte Python.
- Commits `<tipo>: <descrição> (PER-59)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisões para revisão

1. **Período padrão "Last 14 days"** (selecionado no Figma), presets `today`/`week`/`14d` + Custom; o front sempre manda `period`. A API não aceita `30d`.
2. **Ordenação alterável:** a API já aceita `sort=updated|cost` (a spec dizia "fixa", mas a PER-73 abriu o parâmetro). O botão alterna "Updated first ↓" ↔ "Highest cost first ↓"; `?sort=cost` na URL, `updated` é o padrão e fica fora da URL; trocar a ordem volta para a página 1.
3. **`page_size` = 25** (padrão da API). O Figma mostra 9 por página só para caber na prancheta.
4. **Status é seleção única** (o `Select` do kit), com as opções de `PILL_LABELS`; a API aceita `state` repetível, mas o Figma tem um único dropdown. Type usa `options.types` da resposta.
5. **"Answer" leva ao detalhe da execução** (`executionPath(identifier)`), como o `QuestionCard` da Overview; a ação de responder é da sub-issue "Ações". O botão só aparece com `state == "waiting"`.
6. **"View diff"** = `links.pr + "/files"` se houver PR, senão `links.compare`; sem nenhum dos dois, o botão some. **"View PR ↗"** = `links.pr ?? pr.url`; sem URL, some. Ambos abrem em aba nova (`ExternalLinkButton`, `size="small"`).
7. **Linha aberta não vai para a URL** (a spec só lista filtros, período, ordenação e página). Guarda-se o `identifier` aberto; ao trocar filtro/página, se ele não estiver na página, nada fica aberto. O polling não fecha a linha.
8. **Polling:** 30 s (`SHELL_POLL_MS`) enquanto alguma linha da página estiver em `running`, `waiting` ou `queued`; 5 min caso contrário. 30 s e não menos porque `/api/executions` consulta o Temporal e o `usePolling` aborta a chamada anterior.
9. **Progresso da linha:** `StageProgress` + nome da etapa em texto simples (`STAGE_LABELS`; `queued` mostra a etapa "Planning" como no Figma, com `stage ?? "plan"`) + `StatusLine` abaixo. Merged mostra "Done" + "✓ Merged".
10. **`Disclosure` vai para `components/`** (é componente base do kit), mas não entra na `ComponentGallery` nesta task, para não conflitar com PER-60/PER-64; fica anotado no PR.
11. **Temporal fora / `truncated`:** `Alert` persistente acima da tabela, com os textos da Projects ("Can't reach Temporal" / "Some runs aren't counted"), adaptados: "Live states are unavailable." e "There are too many runs in this period. Choose a shorter one.".
12. **Subtítulo** usa o `total` da resposta: "`{total} issues · every issue the factory picked up, through Planning, Implementation and Review.`" (singular "issue" para 1).

## Review Focus

- Trocar filtro e a carga do filtro novo falhar ou demorar: não mostrar linhas do filtro antigo como se fossem do novo (mesmo padrão `LoadError`/`key` da Projects). Teste na Task 3.
- Página na URL além do fim (`?page=9` com 42 issues) ou polling que reduz o total: em vez de "No issues in this period", a tela volta para a última página válida via `setPage`. Teste na Task 3.
- Linha sem custo, tokens, `updated_at`, `stage` ou com `state` desconhecido (`idle`, `legacy`, `null`): "—" e nada de "null"/"undefined"; a linha expandida não quebra (`StateBlock`/`StatusLine` já devolvem null). Teste na Task 2.
- Clicar em "View diff"/"Open in Linear"/"Answer" dentro da linha expandida não pode recolher a linha; Enter/Espaço no chevron e na linha expandem, mas teclas vindas de botões internos não. Teste na Task 2.
- Título longo corta com "…" sem empurrar Cost/Tokens/Updated (CSS `text-overflow: ellipsis` com `min-width: 0`); conferir visualmente no fim.

---

### Task 1: `Disclosure`

**Files:**
- Create: `frontend/src/components/Disclosure.tsx`, `frontend/src/components/Disclosure.module.css`
- Test: `frontend/src/components/Disclosure.test.tsx`

**Interfaces:**
- Produces: `export function Disclosure({ open, onToggle, label }: { open: boolean; onToggle: () => void; label: string }): JSX.Element` — `<button type="button" aria-expanded={open} aria-label={label}>` com o chevron (› fechado, ⌄ aberto; Figma `206:5132`) em CSS/SVG (`icons/chevron-down.svg` girado −90° quando fechado). `onClick` chama `e.stopPropagation()` e depois `onToggle()`.

- [ ] **Step 1: Write the failing test** — `Disclosure.test.tsx`:
  - `"mostra aria-expanded conforme open"`: render com `open={false}` → `getByRole("button", { name: "Expand ATL-157" })` tem `aria-expanded="false"`; rerender `open` → `"true"`.
  - `"chama onToggle uma vez e não propaga o clique"`: dentro de `<div onClick={pai}>`, clicar → `onToggle` 1×, `pai` 0×.
- [ ] **Step 2:** `cd frontend && npx vitest run src/components/Disclosure.test.tsx` → FAIL (módulo não existe).
- [ ] **Step 3:** Implementar conforme o Interfaces e o nó `206:5132` (tamanho, cor `--color-text-muted`, foco visível).
- [ ] **Step 4:** Mesmo comando → PASS.
- [ ] **Step 5: Commit** — `feat: componente Disclosure (PER-59)`.

### Task 2: Tabela com a `Issue row` calma e a linha expandida

**Files:**
- Create: `frontend/src/pages/executions/types.ts`, `executionLinks.ts`, `ExecutionsTable.tsx`, `ExecutionsTable.module.css`, `ExpandedRow.tsx`, `ExpandedRow.module.css`
- Test: `frontend/src/pages/executions/executionLinks.test.ts`, `ExecutionsTable.test.tsx`

**Interfaces:**
- Consumes: `Disclosure` (Task 1); `IssueExpandedData` (`api/types`); `StageProgress`, `StatusLine`, `Stepper`, `StateBlock`, `MetaLine`, `STAGE_LABELS`, `pillState`, `Button`, `ExternalLinkButton`, `formatCost`, `formatTokens`, `formatRelative` (`components/`); `PIPELINE_EXAMPLES`, `PIPELINE_NOW` (`components/pipelineExamples`) nos testes.
- Produces:

```ts
// types.ts
export type ExecutionItem = IssueExpandedData & {
  question: (NonNullable<IssueExpandedData["question"]> & { comment_id: string | null; answerable: boolean }) | null;
};
export type ExecutionsResponse = {
  items: ExecutionItem[];
  total: number;
  page: number;
  page_size: number;
  options: { types: string[] };
  temporal_available: boolean;
  truncated: boolean;
};
export type ExecutionSort = "updated" | "cost";

// executionLinks.ts
export function diffUrl(item: Pick<IssueExpandedData, "links">): string | null; // links.pr + "/files" ?? links.compare
export function prUrl(item: Pick<IssueExpandedData, "links" | "pr">): string | null; // links.pr ?? pr?.url

// ExecutionsTable.tsx
type ExecutionsTableProps = {
  rows: ExecutionItem[];
  now: Date;
  openId: string | null;
  onToggle: (identifier: string) => void;   // a página decide: abrir esta, fechar se já aberta
  onOpenExecution: (identifier: string) => void;
  onAnswer: (identifier: string) => void;
};
export function ExecutionsTable(props: ExecutionsTableProps): JSX.Element;
```

Colunas "Issue", "Progress", "Cost", "Tokens", "Updated" (Cost/Tokens à direita). Célula Issue: `Disclosure` + identificador mono + título com reticências. Linha inteira clicável (`onToggle`), Enter/Espaço só quando `e.target === e.currentTarget` (como no `IssueTable`). A linha expandida é um `<tr>` seguinte com `<td colSpan={5}>` e `ExpandedRow`.

`ExpandedRow({ item, now, onOpenExecution, onAnswer })`: `Stepper` → `StateBlock` → `MetaLine` → barra de ações (esquerda) + `Button` "Open execution →" (direita, sempre). Ações por `pillState(item.state)`: `waiting` → `Button variant="primary"` "Answer" + "View diff"; `running`/`stopped` → "View diff"; `merged` → "View PR" (`ExternalLinkButton`, que já põe "  ↗"); `failed`/`queued`/null → nenhuma. A barra de ações tem `onClick={e => e.stopPropagation()}` e a própria linha expandida não chama `onToggle`.

- [ ] **Step 1: Write the failing tests**
  - `executionLinks.test.ts`: `diffUrl` com `links.pr = "https://github.com/o/r/pull/142"` → `".../pull/142/files"`; sem PR e com `compare` → o `compare`; sem nenhum → `null`. `prUrl` prefere `links.pr`, cai para `pr.url`, senão `null`.
  - `ExecutionsTable.test.tsx` (linhas a partir de `PIPELINE_EXAMPLES`, com `tokens`/`updated_at` preenchidos e `now = PIPELINE_NOW`):
    - `"mostra uma linha por issue com progresso, custo, tokens e updated"`: cabeçalhos exatamente `["Issue","Progress","Cost","Tokens","Updated"]`; linha do `running` com `"$3.12"`, `"82,410"`, `"2m ago"`, texto `"Implementation"` e `"Running"`.
    - `"queued sem custo mostra traço"`: custo e tokens `"—"`, etapa `"Planning"`, status `"Queued"`.
    - `"state desconhecido não quebra"`: item com `state: "idle"`, `stage: null`, `updated_at: null`, `tokens.cost_usd: null` → nenhum texto contém `"null"`/`"undefined"`; células com `"—"`.
    - `"clicar na linha ou no chevron chama onToggle"`; `"Enter na linha chama onToggle, Enter num botão interno não"`.
    - `"ações por estado"` (`it.each` dos seis): botões visíveis na linha expandida — waiting `["Answer","View diff","Open execution →"]`; running/stopped `["View diff","Open execution →"]`; merged `["View PR ↗","Open execution →"]` (link com `href` do PR); failed/queued `["Open execution →"]`.
    - `"View diff some sem PR e sem compare"`.
    - `"clicar em View diff, Answer ou Open in Linear não chama onToggle"`; `"Answer chama onAnswer e Open execution chama onOpenExecution com o identifier"`.
- [ ] **Step 2:** `cd frontend && npx vitest run src/pages/executions` → FAIL.
- [ ] **Step 3:** Implementar `types.ts`, `executionLinks.ts`, `ExecutionsTable.tsx`, `ExpandedRow.tsx` e os CSS, conferindo `196:4929` e `214:5120` com `get_design_context`. Ajustar os `PIPELINE_EXAMPLES` nos testes por spread (não alterar `pipelineExamples.ts`).
- [ ] **Step 4:** Mesmo comando → PASS.
- [ ] **Step 5: Commit** — `feat: tabela de execuções com linha expandida (PER-59)`.

### Task 3: `ExecutionsPage` (filtros, período, ordenação, paginação, estados e polling)

**Files:**
- Create: `frontend/src/pages/executions/useExecutionFilters.ts`, `ExecutionsPage.module.css`
- Modify: `frontend/src/pages/executions/ExecutionsPage.tsx`
- Test: `frontend/src/pages/executions/ExecutionsPage.test.tsx`

**Interfaces:**
- Consumes: Task 2 (`ExecutionsTable`, `ExecutionsResponse`, `ExecutionSort`); `useFilterParams`, `FilterBar`, `Select`, `PeriodPicker`, `Pagination`, `Alert`, `EmptyState`, `Button` (`components/`); `apiGet`, `UnauthorizedError`, `usePolling`, `useAuth`; `executionPath`, `PAGES`; `SHELL_POLL_MS` (`shell/useShellData`).
- Produces:

```ts
// useExecutionFilters.ts
export const EXECUTION_PRESETS: PresetPeriod[] = ["today", "week", "14d"];
export const PAGE_SIZE = 25;
export function useExecutionFilters(): {
  filters: Filters; setFilter; setPeriod; setPage;          // de useFilterParams({ defaultPeriod: "14d", presets: EXECUTION_PRESETS, states: Object.keys(PILL_LABELS) })
  sort: ExecutionSort; toggleSort: () => void;              // ?sort=cost; toggle apaga "page"
  apiQuery: string;                                         // query de useFilterParams + sort (se cost) + page_size=25
};
```

Página (Figma `197:4841`): `h1` "Executions"; subtítulo da decisão 12; `FilterBar` com `Select` "Status"/"All statuses" e "Type"/"All types" e `PeriodPicker`; `Alert`s da decisão 11; painel "All issues" + `"{total} issues"` + botão de ordenação; `ExecutionsTable`; `Pagination` (`noun="issues"`, `pageSize={PAGE_SIZE}`). Carregamento: `role="status" aria-label="Loading executions"` com placeholders de linha. Vazio: `EmptyState` "No issues in this period" / "Issues the factory picks up from Linear show up here." Falha: `Alert` danger "Couldn't load executions" (sem dados do filtro atual) ou attention "Couldn't refresh executions" (com dados), ambos com "Retry". Dados marcados com a `key` da query (padrão `LoadError` da `ProjectsPage`). `openId` em `useState`; `onToggle` alterna. Intervalo do polling pela decisão 8. Sem rodapé "Illustrative data".

- [ ] **Step 1: Write the failing tests** — `ExecutionsPage.test.tsx`, com `fetch` mockado e `<Url />` como em `ProjectsPage.test.tsx`:
  - `"chama a API com período 14d, page_size 25 e sort padrão"`: primeira chamada `"/api/executions?period=14d&page_size=25"` (ordem dos params conforme `apiQuery`; comparar com `URLSearchParams`).
  - `"mostra o total no subtítulo e no painel"`: `total: 42` → `"42 issues · every issue the factory picked up, through Planning, Implementation and Review."` e `"42 issues"` no painel.
  - `"filtro Status vai para a URL e para a API e zera a página"`: de `?page=2`, escolher "Failed" → URL `state=failed` sem `page`; chamada com `state=failed`.
  - `"Type usa options.types"`; `"período Today vai para a URL"` (`period=today`).
  - `"ordenação alterna e vai para a URL"`: clicar "Updated first ↓" → URL `sort=cost`, botão "Highest cost first ↓", chamada com `sort=cost`; clicar de novo → sem `sort`.
  - `"paginação"`: `total: 42` → `"Showing 1–25 of 42 issues"`; clicar "2" → URL `page=2`, chamada com `page=2`.
  - `"página além do fim volta para a última"`: URL `?page=9`, resposta `total: 42, items: []` → URL vira `page=2`.
  - `"lista vazia"`: `total: 0` → `"No issues in this period"`.
  - `"filtro novo com falha não mostra as linhas do anterior"`: carga 1 ok, troca o filtro, carga 2 rejeita → nenhuma linha da carga 1; `Alert` "Couldn't load executions".
  - `"falha de polling mantém as linhas"` → linhas + "Couldn't refresh executions".
  - `"Temporal fora e truncated mostram Alert"`.
  - `"uma linha aberta por vez"`: abrir A, depois B → só B tem `aria-expanded="true"`; clicar B de novo fecha.
  - `"Open execution navega para o detalhe"` e `"Answer navega para o detalhe"`: rota `/executions/:ref` no `MemoryRouter` mostra o `ref`.
  - `"não mostra Illustrative data"`.
  - `"polling usa 30 s com issue rodando e 5 min sem"` (`vi.useFakeTimers`, avançar 30 s e contar chamadas).
- [ ] **Step 2:** `cd frontend && npx vitest run src/pages/executions/ExecutionsPage.test.tsx` → FAIL.
- [ ] **Step 3:** Implementar `useExecutionFilters.ts`, `ExecutionsPage.tsx` e o CSS (conferir `197:4841` e `214:5706`). A correção da página além do fim: `useEffect` que, com dados da `key` atual, `total > 0` e `items.length === 0` e `page > 1`, chama `setPage(Math.ceil(total / PAGE_SIZE))`.
- [ ] **Step 4:** Mesmo comando → PASS; depois `npx vitest run src/App.test.tsx` → PASS (rota `/executions` deixa de ser `EmptyPage`; ajustar o teste do App só se ele checar o título provisório).
- [ ] **Step 5: Commit** — `feat: tela Executions (PER-59)`.

### Task 4: Docs, conferência visual e fechamento

**Files:**
- Modify: `docs/architecture.md:171` (frase sobre a Executions)

- [ ] **Step 1:** Acrescentar em `docs/architecture.md:171`, depois da frase da Usage: "A Executions (PER-59) lê `/api/executions` com filtros, período, `sort` e página na URL (`useFilterParams` + `?sort=cost`), `page_size` 25, polling de 30 s enquanto houver issue `running`/`waiting`/`queued` na página (5 min sem), e expande uma linha por vez com `Stepper`, `StateBlock` e `MetaLine`; o `Disclosure` é base em `components/`." README não muda (nenhum comando novo).
- [ ] **Step 2:** `cd frontend && npm test` → todos PASS; `npm run build` → sem erro de tipo.
- [ ] **Step 3:** Subir `npm run dev -- --port 5159 --strictPort` com a API local (ou mock) e comparar `/executions` com o screenshot de `197:4839` e a linha expandida com `214:5120` nos seis estados (título longo com "…", colunas alinhadas, cores dos tokens). Corrigir divergências.
- [ ] **Step 4: Commit** — `docs: tela Executions na arquitetura (PER-59)`.
