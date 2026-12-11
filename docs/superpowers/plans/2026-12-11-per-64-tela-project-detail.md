# Tela Project detail (PER-64) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a página provisória de `/projects/:id` pelo detail do projeto: cabeçalho, Performance (5 KPIs atual × anterior), Up next, About, Where time and money go, Recent issues, estado vazio, carregando e 404.

**Architecture:** Só front; a API já entrega tudo (`GET /api/projects/{project_id}`, PER-29 parte 2; as pendências da PER-73 — `header.running`, `header.repo_url`, `up_next.total`, `recent[].stages` — já estão em `src/software_factory/ui/projects.py` e `ui/up_next.py`). `ProjectDetailPage` faz polling de `/api/projects/{id}?period=14d`, formata com funções puras de `format.ts` e desenha seções em componentes da pasta `pages/project-detail/`. Reusa os componentes base (`KpiCard`, `IssueTable`, `StageProgress`, `StatusPill`, `Button`/`ExternalLinkButton`, `EmptyState`, `Alert`).

**Tech Stack:** React 19, react-router 8, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** [PER-64](https://linear.app/joao-vitor-zanardo/issue/PER-64/gui-tela-project-detail-desempenho-proximas-issues-custo-e-estado) (épica PER-11); Figma `eLOI66VDQzsrco0jfPR90Q`: Project detail `117:5149` (conteúdo `117:5193`), vazio `144:3494` (conteúdo `144:3496`, empty state `144:3670`), `Mini pipeline` `117:3569` (= `StageProgress`). Contrato da API: `docs/architecture.md` (`/api/projects/{project_id}`) e `src/software_factory/ui/projects.py::project_detail`.

## Global Constraints

- Worktree `/home/joaov/projects/sf-wt/per-64`, branch `feat/per-64-project-detail`; caminhos absolutos; não criar outro worktree.
- PER-59 (`pages/executions/`) e PER-60 (`pages/execution-detail/`) rodam em paralelo: só criar/alterar arquivos em `frontend/src/pages/project-detail/` e uma linha de `docs/architecture.md` (Task 4). Não mexer em `components/`, `shell/`, `api/`, `App.tsx` nem no back. Uma tela não importa de outra (`pages/projects`, `pages/overview`, `pages/usage` ficam de fora).
- Antes de cada componente visual, conferir o nó do Figma (`get_design_context`/`get_screenshot` com o fileKey acima) e seguir medidas, tipografia e tokens dele.
- Textos da UI em inglês; comentários, docs e commits em português. Nenhum hex fora de `tokens.css` (há teste em `styles/tokens.test.ts`).
- Tokens: `--color-status-running` (badge "N running"), `--color-chart-planning`, `--color-chart-implementation`, `--color-chart-review` (barras), `--color-bg-badge` (chave e identificadores), `Numeric/24 Semi Bold` (valores dos KPIs, já no `KpiCard`). As barras de tempo e custo nunca usam cor de status.
- Não aparecem: "Illustrative data", "Review follow-ups" (a API não tem o dado), `PeriodPicker`.
- Comparativo dos KPIs sempre "vs previous 14 days"; menos é "−" (U+2212), não hífen.
- Durante a task, rodar só o teste afetado (`cd frontend && npx vitest run src/pages/project-detail/<arquivo>`); no fim, `cd frontend && npm test && npm run build`. Back não muda: não rodar a suíte Python.
- Commits `<tipo>: <descrição> (PER-64)` terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisões para revisão

1. **Período fixo de 14 dias, sem seletor.** O Figma não tem `PeriodPicker` e o subtítulo é "Last 14 days · compared with the 14 days before"; o front sempre manda `?period=14d`.
2. **"Review follow-ups" sai** (a API não tem o dado; a própria issue autoriza). Rodapé fica só com "Stats cover issues merged by the factory in the selected period." e "Issue tracking powered by Linear ↗" (`https://linear.app`, como na Projects).
3. **Breadcrumb não muda:** continua mostrando o `id` da URL (o shell é compartilhado com PER-59/PER-60). Trocar pelo nome do projeto fica como follow-up.
4. **Deltas dos KPIs:** sem `current` ou `previous` (null) o card não mostra linha de comparação; diferença zero mostra "Same as previous 14 days". Contagens "+4"/"−2"; tempo "↓ 53m"/"↑ 12m" (seta do `KpiCard`, `trend`); First-pass green em pontos percentuais inteiros ("+8 pp"); custo "−$0.18".
5. **Durações curtas** (`formatSpan`): "45s", "14m", "2h 06m" (sem segundos acima de 1 min), como no Figma. O `formatDuration` compartilhado ("14m 00s") não é usado aqui.
6. **Tempo no To Do** (`in_todo_s`): "<1m" → "just now"; "Xm", "Xh", "Xd" (truncado). Bloqueada: "waits for ATL-148" (vários: "waits for ATL-148, ATL-150"), no lugar do tempo.
7. **Up next indisponível:** `reason == "not_configured"` → "Linear isn't connected, so the To Do queue can't be shown."; `"unavailable"` → "Couldn't reach Linear. Trying again shortly."; disponível sem itens → "No issues in To Do". Subtítulo sem `total` (null) vira "Next 5 issues in To Do · …"; com `total`, "Next 5 of 12 issues in To Do · ordered by Linear priority, then created date". "View all in Linear ↗" aponta para `header.url` (sem URL, some).
8. **Badge "Queued" do Up next** usa `StatusPill state="queued"` (igual ao mock). A linha inteira é link externo para `item.url` (nova aba); sem URL, não é link.
9. **Badge "N running"** só aparece com `header.running > 0` (null com Temporal fora ou zero: some).
10. **Linha do cabeçalho:** itens nulos saem; "N issues done by the factory since Sep 3" só com `done.since`; com `merged == 1`, "issue". Data em `en-US`, `month: "short", day: "numeric"`, `timeZone: "UTC"`.
11. **Botões do cabeçalho:** "Open in Linear ↗" (`header.url`) e "`<repo>` on GitHub ↗" (`header.repo_url`); cada um some sem URL. No estado vazio o `EmptyState` leva "Open in Linear" sem seta (Figma `144:3670`).
12. **About:** Linear "`<name> · <prefix>` ↗" (`about.links.linear`), Repository com o host e caminho sem `https://` (`github.com/acme/atlas ↗`), Test command em mono, Labels juntas por ", "; valor nulo ou lista vazia → "—". Descrição nula: parágrafo some.
13. **Where time and money go:** largura da barra = `cost_share` (0–1; null → 0); texto "`<span> · <custo> · <share>`" com "—" em cada parte nula; `cost_share` vira % inteiro.
14. **Recent issues:** `IssueTable` com `renderProgress={StageProgress}` (stepper do v3) e `tokenStyle="compact"`, status real da linha (`state`) e `onOpen` → `executionPath(identifier)`. Lista vazia (não deve ocorrer fora do estado vazio) → `EmptyState` "No recent issues".
15. **Polling de 30 s** (como Overview/Projects/Usage), sempre — a tela não sabe sem consultar se há issue rodando.
16. **404** → `EmptyState` "Project not found" / "This project isn't connected to the factory." com botão "All projects" (link interno). **Falha sem dados** → `Alert` danger "Couldn't load project" + Retry; **falha com dados** → `Alert` attention "Couldn't refresh project · Showing the last loaded data." + Retry. **Temporal fora** → `Alert` attention "Can't reach Temporal" / "Running counts and issue status are unavailable."; **`truncated`** → `Alert` info "Some runs aren't counted" / "There are too many runs in this period.".
17. **Carregando:** `role="status"` `aria-label="Loading project"` com blocos placeholder (cabeçalho, 5 cards, painéis), sem dados de outro projeto: trocar de `:id` zera a tela (dados marcados com o id, como a `key` da Projects).

## Review Focus

- Trocar de projeto (`:id` muda) com a carga nova lenta ou falhando: nunca mostrar o projeto anterior com o novo id. Teste na Task 4.
- Falha de polling depois de carregar: a tela continua com os dados e mostra o aviso. Teste na Task 4.
- Campos nulos (`performance.*.current/previous`, `cost_share`, `time_median_s`, `about.*`, `header.repo`, `done.since`): nada de "null", "NaN" ou "undefined" na tela. Teste nas Tasks 1–3.
- `up_next` com `available: false` ou `items: []`: painel com mensagem, sem quebrar o layout. Teste na Task 3.
- `id` com caracteres especiais na URL: a chamada usa `encodeURIComponent`. Teste na Task 4.

---

### Task 1: Tipos e formatação

**Files:**
- Create: `frontend/src/pages/project-detail/types.ts`, `frontend/src/pages/project-detail/format.ts`
- Test: `frontend/src/pages/project-detail/format.test.ts`

**Interfaces:**
- Consumes: `IssueRowData`, `Stages` (`api/types`); `formatCost` (`components/format`).
- Produces:

```ts
// types.ts — contrato de GET /api/projects/{id}
export type Pair = { current: number | null; previous: number | null };
export type ProjectHeader = {
  id: string; name: string; prefix: string | null; url: string | null; repo: string | null;
  default_branch: string | null; done: { merged: number; since: string | null };
  running: number | null; repo_url: string | null;
};
export type Performance = {
  merged: Pair; cycle_time_median_s: Pair; first_pass_green: Pair;
  human_interventions: Pair; cost_per_merged_usd: Pair;
};
export type UpNextItem = {
  identifier: string; title: string; url: string | null; type: string;
  priority: { value: number; label: string | null }; todo_since: string | null; in_todo_s: number;
  blocked_by: { identifier: string; title: string; state: string | null; url: string | null }[];
};
export type UpNext = { available: boolean; reason: "not_configured" | "unavailable" | null; fetched_at: string | null; total: number | null; items: UpNextItem[] };
export type About = { description: string | null; links: { linear: string | null; repo: string | null }; test_command: string | null; labels: string[] };
export type StageSpend = { stage: "plan" | "implement" | "review"; time_median_s: number | null; cost_median_usd: number | null; cost_share: number | null };
export type RecentRow = IssueRowData & { stages: Stages };
export type ProjectDetailResponse = {
  header: ProjectHeader; empty: boolean; performance: Performance | null; up_next: UpNext | null;
  about: About | null; where_time_and_money_go: StageSpend[] | null; recent: RecentRow[] | null;
  temporal_available: boolean; truncated: boolean;
};

// format.ts
export type Delta = { detail?: string; trend?: "up" | "down" };
export function formatSpan(seconds: number | null): string;          // Decisão 5
export function formatSince(iso: string): string;                    // "Sep 3"
export function headerMeta(h: ProjectHeader): string[];               // Decisão 10
export function countDelta(p: Pair): Delta;
export function spanDelta(p: Pair): Delta;
export function pointsDelta(p: Pair): Delta;
export function costDelta(p: Pair): Delta;
export function formatRate(rate: number | null): string;             // 0.72 → "72%", null → "—"
export function inTodoLabel(seconds: number): string;                // Decisão 6
export function upNextMeta(item: UpNextItem): string;                // "Feature · Urgent · in To Do for 2d"
export function upNextSubtitle(count: number, total: number | null): string;
export function stageSpendText(s: StageSpend): string;               // "14m · $0.21 · 15%"
export function linkText(url: string): string;                       // "https://github.com/acme/atlas" → "github.com/acme/atlas"
```

- [ ] **Step 1: Write the failing tests** (`format.test.ts`), um `it` por função, com estes casos:

```ts
expect(formatSpan(840)).toBe("14m");
expect(formatSpan(7560)).toBe("2h 06m");
expect(formatSpan(11520)).toBe("3h 12m");
expect(formatSpan(45)).toBe("45s");
expect(formatSpan(null)).toBe("—");
expect(formatSince("2026-09-03T10:00:00Z")).toBe("Sep 3");
expect(headerMeta({ ...HEADER, prefix: "ATL", repo: "acme/atlas", default_branch: "main", done: { merged: 42, since: "2026-09-03T00:00:00Z" } }))
  .toEqual(["Linear project ATL", "Repo acme/atlas", "Default branch main", "42 issues done by the factory since Sep 3"]);
expect(headerMeta({ ...HEADER, prefix: null, repo: null, default_branch: null, done: { merged: 0, since: null } })).toEqual([]);
expect(headerMeta({ ...HEADER, done: { merged: 1, since: "2026-09-03T00:00:00Z" } })).toContain("1 issue done by the factory since Sep 3");
expect(countDelta({ current: 18, previous: 14 })).toEqual({ detail: "+4 vs previous 14 days" });
expect(countDelta({ current: 5, previous: 7 })).toEqual({ detail: "−2 vs previous 14 days" });
expect(countDelta({ current: 3, previous: 3 })).toEqual({ detail: "Same as previous 14 days" });
expect(countDelta({ current: 3, previous: null })).toEqual({});
expect(spanDelta({ current: 11520, previous: 14700 })).toEqual({ detail: "53m vs previous 14 days", trend: "down" });
expect(pointsDelta({ current: 0.72, previous: 0.64 })).toEqual({ detail: "+8 pp vs previous 14 days" });
expect(costDelta({ current: 1.42, previous: 1.6 })).toEqual({ detail: "−$0.18 vs previous 14 days" });
expect(formatRate(0.72)).toBe("72%");
expect(inTodoLabel(2 * 86400 + 5)).toBe("2d");
expect(inTodoLabel(5 * 3600)).toBe("5h");
expect(inTodoLabel(30)).toBe("just now");
expect(upNextMeta(ITEM)).toBe("Feature · Urgent · in To Do for 2d");
expect(upNextMeta({ ...ITEM, priority: { value: 3, label: "Medium" }, blocked_by: [BLOCKER_148] })).toBe("Feature · Medium · waits for ATL-148");
expect(upNextMeta({ ...ITEM, priority: { value: 0, label: null } })).toBe("Feature · in To Do for 2d");
expect(upNextSubtitle(5, 12)).toBe("Next 5 of 12 issues in To Do · ordered by Linear priority, then created date");
expect(upNextSubtitle(1, null)).toBe("Next 1 issue in To Do · ordered by Linear priority, then created date");
expect(stageSpendText({ stage: "plan", time_median_s: 840, cost_median_usd: 0.21, cost_share: 0.15 })).toBe("14m · $0.21 · 15%");
expect(stageSpendText({ stage: "review", time_median_s: null, cost_median_usd: null, cost_share: null })).toBe("— · — · —");
expect(linkText("https://github.com/acme/atlas")).toBe("github.com/acme/atlas");
```

(`HEADER`, `ITEM` e `BLOCKER_148` são fixtures locais do teste; `ITEM` tem `type: "Feature"`, `priority: { value: 1, label: "Urgent" }`, `in_todo_s: 2 * 86400 + 60`, `blocked_by: []`.)

- [ ] **Step 2: Run** `cd frontend && npx vitest run src/pages/project-detail/format.test.ts` — Expected: FAIL (módulo não existe).
- [ ] **Step 3: Implement** `types.ts` e `format.ts` com as assinaturas acima. Valores não finitos contam como null. O sufixo " vs previous 14 days" e o "Same as previous 14 days" ficam numa constante. `spanDelta` usa `formatSpan(|diff|)` e `trend` pelo sinal (zero → sem trend, texto "Same as…"). `pointsDelta` arredonda `diff * 100` para inteiro antes de comparar com zero.
- [ ] **Step 4: Run** o mesmo comando — Expected: PASS.
- [ ] **Step 5: Commit** `feat: tipos e formatação do Project detail (PER-64)`.

---

### Task 2: Cabeçalho e Performance

**Files:**
- Create: `frontend/src/pages/project-detail/ProjectHeader.tsx`, `ProjectHeader.module.css`, `PerformanceCards.tsx`, `PerformanceCards.module.css`
- Test: `frontend/src/pages/project-detail/ProjectHeader.test.tsx`, `PerformanceCards.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`ProjectHeader`, `Performance`, `headerMeta`, `countDelta`, `spanDelta`, `pointsDelta`, `costDelta`, `formatSpan`, `formatRate`); `KpiCard`, `ExternalLinkButton`, `formatCost`; `PAGES` (`shell/pages`).
- Produces: `ProjectHeaderView({ header }: { header: ProjectHeader })` (nome do componente evita choque com o tipo) e `PerformanceCards({ performance }: { performance: Performance })`.

Figma: cabeçalho nos nós de topo de `117:5193`; KPIs `117:5229` (variante `metric` do `KpiCard`).

- [ ] **Step 1: Write the failing tests.**
  - `ProjectHeader.test.tsx` (em `MemoryRouter`): link "← All projects" com `href="/projects"`; `heading` nível 1 "Atlas"; chave "ATL"; "6 running" com `running: 6` e ausente com `running: 0` e `null`; link "Open in Linear ↗" com `href` do `url` e `target="_blank"`; link "acme/atlas on GitHub ↗" com `href` do `repo_url`; sem `url`/`repo_url` nenhum dos dois; a linha de meta mostra os quatro itens de `headerMeta`; nenhum texto "null".
  - `PerformanceCards.test.tsx`: subtítulo "Last 14 days · compared with the 14 days before"; os cinco rótulos na ordem "Merged issues", "Median cycle time", "First-pass green", "Human interventions", "Cost per merged issue"; com os valores do Figma, mostra "18"/"+4 vs previous 14 days", "3h 12m"/"↓ 53m vs previous 14 days", "72%"/"+8 pp vs previous 14 days", "5"/"−2 vs previous 14 days", "$1.42"/"−$0.18 vs previous 14 days"; com todos os `current`/`previous` nulos, cinco "—" e nenhuma linha "vs previous".
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/pages/project-detail/ProjectHeader.test.tsx src/pages/project-detail/PerformanceCards.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Implement.** Header: `Link` interno "← All projects" para `PAGES.projects.path`; chave com fundo `--color-bg-badge`; badge com `--color-status-running`; `ExternalLinkButton` para os dois links (o texto já ganha a seta). Linha de meta: itens de `headerMeta` separados por " · ". Performance: `<section>` com `h2` "Performance" + subtítulo; grade de 5 `KpiCard variant="metric"`, com `{...delta}` espalhado nas props `detail`/`trend`.
- [ ] **Step 4: Run** o mesmo comando — Expected: PASS.
- [ ] **Step 5: Commit** `feat: cabeçalho e Performance do Project detail (PER-64)`.

---

### Task 3: Up next, About e Where time and money go

**Files:**
- Create: `frontend/src/pages/project-detail/Card.tsx`, `Card.module.css` (superfície com título, subtítulo e ação opcional à direita, local à tela), `UpNextPanel.tsx`, `UpNextPanel.module.css`, `AboutPanel.tsx`, `AboutPanel.module.css`, `StageSpendPanel.tsx`, `StageSpendPanel.module.css`
- Test: `frontend/src/pages/project-detail/UpNextPanel.test.tsx`, `AboutPanel.test.tsx`, `StageSpendPanel.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`UpNext`, `About`, `StageSpend`, `upNextMeta`, `upNextSubtitle`, `stageSpendText`, `linkText`); `StatusPill`, `STAGE_LABELS` (`components/StageLabel`).
- Produces:
  - `Card({ title, subtitle, action, children }: { title: string; subtitle?: string; action?: ReactNode; children: ReactNode })`
  - `UpNextPanel({ upNext, linearUrl }: { upNext: UpNext; linearUrl: string | null })`
  - `AboutPanel({ about, name, prefix }: { about: About; name: string; prefix: string | null })`
  - `StageSpendPanel({ stages }: { stages: StageSpend[] })`

Figma: painéis "Up next", "About" e "Where time and money go" dentro de `117:5193` (grid de duas colunas: Up next à esquerda; About e Where time à direita, empilhados).

- [ ] **Step 1: Write the failing tests.**
  - `UpNextPanel.test.tsx`: com 5 itens e `total: 12`, subtítulo de `upNextSubtitle(5, 12)`; cada linha mostra posição "1"…"5", identificador, título, meta ("Feature · Urgent · in To Do for 2d"; a bloqueada "… · waits for ATL-148") e `StatusPill` "Queued"; a linha é link com `href` do `item.url` e `target="_blank"`; item sem `url` não é link; "View all in Linear ↗" com `href` de `linearUrl` e ausente com `linearUrl: null`; `available: false, reason: "not_configured"` mostra "Linear isn't connected, so the To Do queue can't be shown." e nenhuma linha; `reason: "unavailable"` mostra "Couldn't reach Linear. Trying again shortly."; `available: true, items: []` mostra "No issues in To Do".
  - `AboutPanel.test.tsx`: descrição; linha "Linear" com link "Atlas · ATL ↗" para `links.linear`; "Repository" com link "github.com/acme/atlas ↗"; "Test command" "npm test"; "Labels that trigger" "Feature, Bug"; com tudo nulo e `labels: []`, quatro "—", sem parágrafo de descrição e sem links.
  - `StageSpendPanel.test.tsx`: título "Where time and money go", subtítulo "Median per merged issue · share of total cost"; linhas "Planning"/"14m · $0.21 · 15%", "Implementation"/"2h 06m · $0.86 · 61%", "Review"/"52m · $0.35 · 24%"; a barra de cada linha tem `data-stage` = etapa e `style.width` "15%", "61%", "24%"; `cost_share: null` → largura "0%" e texto "— · — · —"; cada barra tem `role="img"` com `aria-label` "Planning: 15% of total cost".
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/pages/project-detail/UpNextPanel.test.tsx src/pages/project-detail/AboutPanel.test.tsx src/pages/project-detail/StageSpendPanel.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Implement.** Up next: `<ol>`; identificador com `--color-bg-badge`; separadores entre linhas como no Figma. About: `<dl>` com quatro pares; links externos em nova aba. StageSpend: trilho com o fundo neutro do Figma e preenchimento pela cor `--color-chart-planning` / `--color-chart-implementation` / `--color-chart-review` conforme `data-stage` (nada de `--color-status-*`); largura limitada a 0–100%.
- [ ] **Step 4: Run** o mesmo comando — Expected: PASS.
- [ ] **Step 5: Commit** `feat: Up next, About e custo por etapa do Project detail (PER-64)`.

---

### Task 4: Página, estados e Recent issues

**Files:**
- Modify: `frontend/src/pages/project-detail/ProjectDetailPage.tsx` (substitui o placeholder)
- Create: `frontend/src/pages/project-detail/ProjectDetailPage.module.css`, `frontend/src/pages/project-detail/fixtures.ts` (resposta completa do Figma "Atlas" e a vazia, para os testes)
- Modify: `docs/architecture.md` (linha de `pages/` em "frontend/src/", logo após a de `projects/` da PER-63)
- Test: `frontend/src/pages/project-detail/ProjectDetailPage.test.tsx`

**Interfaces:**
- Consumes: Tasks 1–3; `apiGet`, `ApiError`, `UnauthorizedError` (`api/client`); `usePolling` (`api/usePolling`); `useAuth` (`auth/AuthContext`, `authEpoch` nas deps, como a Projects); `IssueTable`, `StageProgress`, `EmptyState`, `Alert`, `Button`, `ExternalLinkButton`; `executionPath`, `PAGES` (`shell/pages`).
- Produces: `ProjectDetailPage()` (rota já existe em `App.tsx`: `/projects/:id`).

- [ ] **Step 1: Write the failing tests** (`fetch` mockado como em `pages/projects/ProjectsPage.test.tsx`, `MemoryRouter` com `initialEntries={["/projects/atlas"]}` e `<Route path="/projects/:id">`):
  - chama `/api/projects/atlas?period=14d`; com `id` `"a b/c"` chama `/api/projects/a%20b%2Fc?period=14d`;
  - antes da resposta: `getByRole("status", { name: "Loading project" })`;
  - com a fixture completa: cabeçalho, Performance, Up next, About, Where time and money go e a tabela "Recent issues" com uma linha por `recent[]`, cada uma com o `StageProgress` (`role="img"`) e o status real (ex.: "Failed" numa linha `state: "failed"`, "Merged" noutra); clicar numa linha navega para `executionPath(identifier)`; não aparece "Review follow-ups" nem "Illustrative data"; rodapé com "Stats cover issues merged by the factory in the selected period." e link "Issue tracking powered by Linear ↗";
  - fixture vazia (`empty: true`, seções null): cabeçalho + `EmptyState` "No issues yet" / "Add the Feature or Bug label to an issue in this project to start planning." com link "Open in Linear" para `header.url`; sem "Performance" nem "Recent issues";
  - 404 (`ApiError(404)`): "Project not found" e link "All projects" para `/projects`;
  - 500 sem dados: `Alert` "Couldn't load project" com "Retry" que refaz a chamada;
  - sucesso e depois falha (avançar o timer de 30 s): dados continuam e aparece "Couldn't refresh project";
  - `temporal_available: false`: "Can't reach Temporal"; `truncated: true`: "Some runs aren't counted";
  - trocar `/projects/atlas` → `/projects/infra` com a segunda resposta pendente: "Atlas" some e aparece o carregando.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/pages/project-detail/ProjectDetailPage.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Implement.** `usePolling` com 30 s e deps `[id, authEpoch]`; o loader devolve `{ id, body }` e lança um erro marcado com o `id` (padrão `LoadError` da `ProjectsPage`), para dados e erro de outro `id` não valerem. Ordem na tela: alerts → `ProjectHeaderView` → (vazio ? `EmptyState` : `PerformanceCards` → grid [`UpNextPanel` | `AboutPanel` + `StageSpendPanel`] → `h2` "Recent issues" + `IssueTable rows={recent} tokenStyle="compact" renderProgress={(r) => <StageProgress steps={r.steps} state={r.state} />} onOpen={(ref) => navigate(executionPath(ref))}`) → rodapé. Seção com `up_next` null (não-vazio) mostra o painel com a mensagem de "unavailable". `UnauthorizedError` não mostra alert (o `AuthProvider` cuida). Textos dos estados: Decisões 16 e 17.
- [ ] **Step 4: Run** o mesmo comando — Expected: PASS.
- [ ] **Step 5: Atualizar `docs/architecture.md`:** acrescentar, após a linha de `projects/` (PER-63), `# project-detail/ (PER-64) lê /api/projects/{id}?period=14d (período fixo, sem seletor) com polling de 30 s; Recent issues usa IssueTable + StageProgress; "Review follow-ups" fica de fora (sem dado na API)`.
- [ ] **Step 6: Verificar tudo:** `cd frontend && npm test && npm run build` — Expected: todos os testes passam e o build termina sem erro de tipo.
- [ ] **Step 7: Conferir no navegador** com `cd frontend && npm run dev -- --port 5164 --strictPort` (API real ou fixture) contra os screenshots de `117:5193` e `144:3496`; ajustar espaçamentos que divergirem.
- [ ] **Step 8: Commit** `feat: tela Project detail com estados e Recent issues (PER-64)` (inclui `docs/architecture.md`).
