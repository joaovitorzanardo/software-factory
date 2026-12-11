# PER-65 · Tela Usage — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a página provisória `/usage` pela tela que mostra para onde vai o custo estimado: quatro cards, três painéis e a tabela "Issues by cost", com filtros na URL.

**Architecture:** Só front, tudo em `frontend/src/pages/usage/`. `UsagePage` lê os filtros da URL (`useFilterParams`), busca `/api/usage` e `/api/usage/issues?page_size=5` juntos via `usePolling` e passa os dados a componentes de apresentação. Uma peça só, `StackedBar` (CSS), desenha as barras simples, empilhadas e 100%.

**Tech Stack:** React 19, TypeScript, react-router 8, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** [PER-65](https://linear.app/joao-vitor-zanardo/issue/PER-65) + `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` (decisões 2, 3 e 4). Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`, tela `237:5303`, conteúdo `237:5305`, `Usage cost row` `240:5023`.

## Global Constraints

- Só `var(--…)` fora de `styles/tokens.css`; hex solto quebra `tokens.test.ts`. Cores de etapa e mix só de `--color-chart-*`; a única cor de status nas barras/tabela é `--color-status-attention` no outlier.
- Sem biblioteca de gráfico, sem série diária, sem custo por provedor.
- O front não calcula regra de negócio: `outlier`, `median_multiple`, `summary`, `notes`, `drivers`, `kinds[].label`, `window.alert` e `window.alert_at` vêm prontos da API. O front só formata e calcula a geometria das barras e os % do mix.
- Nenhum texto do mock fixo no código além dos rótulos listados aqui; `summary` ou nota `null` = elemento não renderizado.
- UI em inglês; comentários, testes descritivos, docs e commits em português/estilo do repo. Commits `feat: … (PER-65)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Não mexer em `src/`, em `components/` nem em outras páginas: PER-58, PER-63 e PER-66 rodam em paralelo. Exceções: um token em `styles/tokens.css` (Task 1) e `docs/architecture.md` (Task 5). O que for só desta tela fica em `pages/usage/`.
- Caminhos absolutos a partir de `/home/joaov/projects/sf-wt/per-65`. Vite, se precisar, na porta 5165.

## Review Focus

1. **Sessões sem custo conhecido (só Codex):** todo `cost_usd` e `share` pode ser `null`. Espera-se "—" e barra vazia, nunca `NaN%` ou `$0.00`. Testes nas Tasks 1, 3 e 4.
2. **Troca rápida de filtro:** os números da query antiga não podem aparecer sob o filtro novo. Teste na Task 2 (`does not show the previous query's data`).
3. **Falha no polling com a tela já carregada:** mantém os dados e mostra o Alert com "Retry"; em 401 só aparece o `AuthNotice`. Testes na Task 2.
4. **Issue sem backfill:** `project: null` e `title`/`url` `null`. A linha de projeto vira "No project" e não é clicável; a issue mostra só o identificador. Testes nas Tasks 3 e 4.
5. **Limpar vários filtros de uma vez:** `setFilter` chamado em sequência no mesmo clique grava sobre os mesmos `params` e só o último vale. "Clear filters" navega uma única vez. Teste na Task 5.

## Decisões tomadas

O usuário não acompanhou o brainstorming. As três primeiras pedem revisão.

1. **Sem comparação com o período anterior nos cards.** A API não a devolve e a PER-77, que tinha essa decisão em aberto, está Done sem ela. "Est. cost" mostra "24.8M tokens" e "Cost per merged issue" mostra "18 merged". Se quiser a comparação, é issue de back.
2. **"Where in the pipeline" mostra o `label` da API** ("Failure analysis", "Review lenses"), e não o nome cru da activity do mock (`analyze_failure`), em `Mono/12` como no Figma. As lentes ficam agrupadas, sem expandir `members`.
3. **Período padrão "Last 14 days"** (o mock), com os presets Today / This week / Last 14 days / Custom. A API tem default `30d`, então a tela sempre manda `period`.
4. **Textos por regra entram** (PER-31, decisão 4; PER-70). `summary` sai sem negrito, porque a API devolve texto simples; `drivers` é unido com `"; "`.
5. **Cache write:** o Figma usa `color/border/hover`, que não é `color/chart/*`. Entra o alias `--color-chart-cache-write: var(--color-border-hover)`: mesmo visual, e o critério de aceite vale.
6. **"View all issues →" leva a `/executions` sem filtros**, porque a tela Executions ainda não existe.
7. **Tooltip próprio** (hover, valor e %); para leitor de tela, cada barra é `role="img"` com o resumo em `aria-label`.
8. **Polling de 30 s sempre**, como o da casca: a API de Usage não diz se há issue rodando.
9. **Período sem sessões:** os cards ficam (a janela do Claude continua real) e o `EmptyState` toma o lugar dos painéis.
10. **Escalas:** projetos, pelo mais caro; pipeline, pelo tipo de sessão mais caro entre todas as etapas; issues, 136 px para a mais cara das 5 visíveis. O % dentro do mix só aparece a partir de 10%.

## Estrutura de arquivos

Tudo em `frontend/src/pages/usage/`:

| Arquivo | Responsabilidade |
|---|---|
| `types.ts` | formato das duas respostas |
| `usageFormat.ts` | formatação só desta tela |
| `fixtures.ts` | respostas de exemplo (valores do mock), usadas pelos testes |
| `StackedBar.tsx` + `.module.css` | barra e tooltip |
| `useUsageData.ts` | busca das duas rotas e estados |
| `UsageCards.tsx` | quatro cards e a barra da janela |
| `Panel.tsx` + `.module.css` | moldura, título, subtítulo, legenda, nota |
| `ProjectCostPanel.tsx`, `PipelinePanel.tsx`, `TokenMixPanel.tsx` | os três painéis (CSS em `panels.module.css`) |
| `IssueCostTable.tsx` + `.module.css` | tabela |
| `UsagePage.tsx` + `.module.css` | montagem, filtros, estados |

---

### Task 1: Tipos, formatação e `StackedBar`

**Files:**
- Create: `types.ts`, `usageFormat.ts`, `usageFormat.test.ts`, `fixtures.ts`, `StackedBar.tsx`, `StackedBar.module.css`, `StackedBar.test.tsx` (em `frontend/src/pages/usage/`)
- Modify: `frontend/src/styles/tokens.css` (alias `--color-chart-cache-write`, depois de `--color-chart-output`)

**Interfaces — Produces:**

```ts
// types.ts
export type TokensJson = { input: number; output: number; cache_write: number; cache_read: number; in: number; total: number; cost_usd: number | null };
export type ProjectRef = { id: string; name: string | null };
export type StageCosts = Partial<Record<string, TokensJson>>; // só etapas com sessão
export type KindCost = { kind: string; label: string; sessions: number; cost: TokensJson; members?: KindCost[] }; // só no primeiro nível
export type UsageWindow = { utilization: number; resets_at: string; alert: boolean; alert_at: number };
export type UsageResponse = {
  period: { start: string; end: string };
  cards: {
    cost: TokensJson;
    cost_per_merged_issue: { cost_usd: number | null; merged: number };
    cost_per_issue: { median_usd: number | null; mean_usd: number | null; issues: number };
    window: UsageWindow | null;
  };
  by_project: { project: ProjectRef | null; issues: number; cost: TokensJson; share: number | null; stages: StageCosts }[];
  by_kind: { stage: string; cost: TokensJson; sessions: number; kinds: KindCost[] }[];
  token_mix: { stage: string; tokens: TokensJson; sessions: number; cost_per_session_usd: number | null }[];
  options: { projects: ProjectRef[]; types: string[]; epics: { identifier: string; title: string | null }[] };
  summary: string | null;
  notes: { by_kind: string | null; token_mix: string | null };
};
export type UsageIssue = {
  identifier: string; issue_id: string; title: string | null; url: string | null; project: ProjectRef | null; type: string | null;
  cost: TokensJson; stages: StageCosts; sessions: number; rounds: number; fixes: number; questions: number;
  median_multiple: number | null; outlier: boolean; drivers: string[];
};
export type UsageIssuesResponse = { items: UsageIssue[]; total: number; page: number; page_size: number; median_usd: number | null };

// usageFormat.ts
formatShare(share: number | null): string            // 0.408 → "41%"; null/NaN → "—"
formatMultiple(m: number): string                    // 4.14 → "4.1×"
formatClock(iso: string): string                     // "14:30", hora local, en-GB; data inválida → "—"
plural(n: number, um: string, varios?: string): string // "1 issue", "9 issues"
tokensText(total: number): string                    // "24.8M tokens"; 0 → "0 tokens"
stageName(stage: string): string                     // STAGE_LABELS de components/StageLabel; desconhecida → o nome cru
periodText(p: PeriodValue): string                   // "today" | "this week" | "last 14 days" | "last 30 days" | "Dec 1 – Dec 7"

// StackedBar.tsx
export type BarTone = "plan" | "implement" | "review" | "input" | "cache_write" | "cache_read" | "output" | "other";
export type BarSegment = { key: string; label: string; tone: BarTone; value: number; text: string; inner?: string };
export function stageTone(stage: string): BarTone;   // plan/implement/review; resto "other"
export function StackedBar(p: { label: string; segments: BarSegment[]; size: "issue" | "kind" | "project" | "mix"; scale?: number }): JSX.Element;
```

`text` é o conteúdo do tooltip ("Planning · $18.20 · 11%"); `inner` é o texto dentro do segmento. `scale` (0–1, padrão 1) é a largura da barra sobre o espaço disponível. A barra inteira tem `role="img"` e `aria-label` = `"{label}: {text}, {text}"` (só `label` se não houver segmentos).

- [ ] **Step 1: Instalar dependências** (o worktree não tem `node_modules`): `cd /home/joaov/projects/sf-wt/per-65/frontend && npm ci`. Esperado: sai sem erro.

- [ ] **Step 2: Escrever `fixtures.ts`** com `usageFixture: UsageResponse` e `issuesFixture: UsageIssuesResponse`, tipados, com os valores do mock:
  - cards: custo 412.8, total 24_800_000; merged 22.93 / 18; mediana 14.1, média 17.2, 24 issues; janela 0.62, `2026-12-11T14:30:00+00:00`, `alert: false`, `alert_at: 0.8`.
  - `by_project`: Atlas (`p-atlas`) 9 issues, 168.4, share 0.408, etapas 18.2/82.1/68.1; Mobile app (`p-mobile`) 1 issue, 22.3, share 0.054, etapas 3.3/9.9/9.1.
  - `by_kind`: plan 49.00 (`plan` "Planning" 49.00 · 24); implement 190.00 (`implement` "Implementation" 92.40 · 21, `analyze` "Failure analysis" 38.70 · 34); review 173.80 (`lens` "Review lenses" 71.60 · 88).
  - `token_mix`: plan com input/cache_write/cache_read/output 40/180/720/60 (total 1000), custo 49.00, 24 sessões, 2.04; review idem com 173.80, 165, 1.05.
  - `options`: os dois projetos, types `["Bug", "Feature"]`, epics `[{ identifier: "PER-11", title: "Criar GUI" }]`.
  - `summary`, `notes.by_kind` e `notes.token_mix` com uma frase cada.
  - issues: total 24, ATL-142 "Add workspace permissions" 58.40 (etapas 3.0/31.4/24.0), 41 sessões, 3/6/2, `median_multiple` 4.14, `outlier: true`, drivers `["5 red-test fix attempts", "3 review rounds"]`; COM-94 "Coupon stacking rules" 15.60 (2.1/7.0/6.5), 11, 1/0/0, 1.11, `outlier: false`, drivers `["Straight path"]`.

- [ ] **Step 3: Testes que falham**

```ts
// usageFormat.test.ts
expect(formatShare(0.408)).toBe("41%"); expect(formatShare(null)).toBe("—");
expect(formatMultiple(4.14)).toBe("4.1×");
expect(formatClock("2026-12-11T14:30:00+00:00")).toBe("14:30"); expect(formatClock("x")).toBe("—");
expect(plural(1, "issue")).toBe("1 issue"); expect(plural(9, "issue")).toBe("9 issues");
expect(tokensText(24_800_000)).toBe("24.8M tokens"); expect(tokensText(0)).toBe("0 tokens");
expect(stageName("plan")).toBe("Planning"); expect(stageName("deploy")).toBe("deploy");
expect(periodText({ period: "14d" })).toBe("last 14 days");
expect(periodText({ period: "range", from: "2026-12-01", to: "2026-12-07" })).toBe("Dec 1 – Dec 7");
```

`StackedBar.test.tsx`, com dois segmentos (plan 18.2, implement 82.1) e um `review` de valor 0, `label="Atlas"`:
- `getByRole("img", { name: "Atlas: Planning · $18.20, Implementation · $82.10" })` existe: segmento com valor 0, negativo ou `NaN` não entra.
- `container.querySelectorAll("[data-tone]")` tem 2 itens, com `data-tone` `plan` e `implement`, e `style.flexGrow` `18.2` e `82.1`.
- `scale={0.5}` → a barra tem `style.width` `50%`; `scale={NaN}` → `0%`.
- `user.hover` no primeiro segmento mostra `role="tooltip"` com "Planning · $18.20"; `user.unhover` o remove.
- sem segmentos: renderiza `role="img"` com nome "Atlas" e nenhum `[data-tone]`.

- [ ] **Step 4: Rodar e ver falhar:** `cd /home/joaov/projects/sf-wt/per-65/frontend && npx vitest run src/pages/usage`. Esperado: FAIL (módulos inexistentes).

- [ ] **Step 5: Implementar.** Alturas: `issue` 8 px (raio 2, vão 2), `kind` 12 px (raio 2), `project` 20 px (raio 3, vão 2), `mix` 22 px (sem raio nem vão; `inner` em `UI/12 Medium`, `text-primary`). Segmento: `flex: <valor> 1 0`, `min-width: 1px`. Cores por `[data-tone]`: `--color-chart-planning|implementation|review|input|cache-write|cache|output`; `other` = `--color-text-muted`. Tooltip: estado do segmento sob o ponteiro (`onPointerEnter`/`onPointerLeave`), caixa acima do segmento com `position: absolute`, `--color-bg-control`, borda `--color-border-divider`, `--radius-md`, `--shadow-popover`, `UI/12 Regular`, `pointer-events: none`; a barra não pode ter `overflow: hidden`.

- [ ] **Step 6: Rodar e ver passar:** `npx vitest run src/pages/usage src/styles && npm run typecheck`. Esperado: PASS.

- [ ] **Step 7: Commit** `feat: barras e formatos da tela Usage (PER-65)`

---

### Task 2: Busca dos dados e cards

**Files:**
- Create: `useUsageData.ts`, `useUsageData.test.tsx`, `UsageCards.tsx`, `UsageCards.module.css`, `UsageCards.test.tsx`

**Interfaces:**
- Consumes: tipos e formatos da Task 1; `usePolling(load, ms, deps)`, `apiGet`, `UnauthorizedError`, `useAuth().authEpoch`, `KpiCard`.
- Produces:

```ts
export const USAGE_POLL_MS = 30_000;
export const ISSUES_SHOWN = 5;
export type UsageData = { usage: UsageResponse; issues: UsageIssuesResponse };
// `data` é null enquanto não houver resposta da query atual. `failed` ignora UnauthorizedError.
export function useUsageData(query: URLSearchParams): { data: UsageData | null; failed: boolean; reload: () => void };
export function UsageCards(p: { cards: UsageResponse["cards"] }): JSX.Element;
```

- [ ] **Step 1: Testes de `useUsageData` que falham** (`renderHook` dentro de `AuthProvider`, `fetch` simulado):
  - `loads both routes`: com `period=14d&project=p1`, `fetch` é chamado com `/api/usage?project=p1&period=14d` e `/api/usage/issues?project=p1&period=14d&page_size=5` (monte a query nessa ordem no teste) e `data` traz as duas respostas.
  - `drops page`: query com `page=3` não manda `page` a nenhuma das rotas (a tela não pagina).
  - `does not show the previous query's data`: carrega com `period=14d`; `rerender` com `period=today` e `fetch` pendente → `data` é `null`; ao resolver, `data` é o novo.
  - `keeps data when polling fails`: carrega, o polling seguinte responde 500 → `data` mantido e `failed === true`.
  - `401 is not a failure`: `fetch` responde 401 → `failed === false`, `data === null`.
- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/pages/usage/useUsageData.test.tsx`.
- [ ] **Step 3: Implementar.** O `load` devolve `{ query: texto, usage, issues }` (um `Promise.all` com o mesmo `signal`); o hook só expõe `data` quando `carregado.query === texto`. `deps` = `[texto, authEpoch]`.
- [ ] **Step 4: Testes de `UsageCards` que falham:**
  - com `usageFixture.cards`: "Est. cost" / "$412.80" / "24.8M tokens"; "Cost per merged issue" / "$22.93" / "18 merged"; "Median cost per issue" / "$14.10" / "mean $17.20 · 24 issues"; "Claude window" / "62%" / "resets 14:30 · alert at 80%"; `getByRole("meter", { name: "Claude 5h window" })` com `aria-valuenow` 62 e `data-alert="false"`.
  - `alert: true` → `data-alert="true"`.
  - `window: null` → valor "—", "Usage unavailable", sem `meter`.
  - custos `null`, `merged: 0`, `issues: 0`, `total: 0` → "—" nos três, "0 tokens", "0 merged", "0 issues" (sem "mean —").
- [ ] **Step 5: Implementar `UsageCards`:** quatro `KpiCard` numa linha flex (gap 16, `align-items: flex-start`). A barra da janela vai em `children`: trilho 100% × 6 px, raio 3, `--color-border-default`; preenchimento `--color-text-secondary`, ou `--color-status-attention` com `data-alert="true"`; largura limitada a 0–100%.
- [ ] **Step 6: Rodar e ver passar:** `npx vitest run src/pages/usage && npm run typecheck`.
- [ ] **Step 7: Commit** `feat: dados e cards da tela Usage (PER-65)`

---

### Task 3: Os três painéis

**Files:**
- Create: `Panel.tsx`, `Panel.module.css`, `ProjectCostPanel.tsx`, `PipelinePanel.tsx`, `TokenMixPanel.tsx`, `panels.module.css`, `panels.test.tsx`

**Interfaces:**
- Consumes: `StackedBar`, `stageTone`, formatos e fixtures (Task 1); `formatCost`, `StageLabel`.
- Produces:

```ts
export type LegendItem = { tone: BarTone; label: string };
Panel(p: { title: string; subtitle: string; legend?: ReactNode; note?: string | null; children: ReactNode })  // <section aria-label={title}>
Legend(p: { items: LegendItem[] })
export const STAGE_LEGEND: LegendItem[];
ProjectCostPanel(p: { rows: UsageResponse["by_project"]; periodLabel: string; onSelect: (projectId: string) => void })
PipelinePanel(p: { groups: UsageResponse["by_kind"]; note: string | null })
TokenMixPanel(p: { rows: UsageResponse["token_mix"]; note: string | null })
```

- [ ] **Step 1: Testes que falham** (`panels.test.tsx`)
  - `ProjectCostPanel`: região "Cost by project and stage"; subtítulo "Estimated cost, last 14 days. Each bar splits the project's cost by pipeline stage." (apóstrofo tipográfico `’`, como no Figma); legenda Planning / Implementation / Review; Atlas com "9 issues", "$168.40", "41%" e barra de largura `100%`; Mobile app com "1 issue" e barra com largura proporcional a 22.3/168.4. Clicar no botão "Filter by Atlas" chama `onSelect("p-atlas")`.
  - `ProjectCostPanel` com `project: null`: "No project", sem botão. Com `project.name: null`: mostra o id.
  - `ProjectCostPanel` com custo e share `null`: "—" duas vezes, nenhum `[data-tone]` na barra e nenhum "NaN" no texto do painel.
  - `PipelinePanel`: "Where in the pipeline" / "Cost by session type, grouped by stage · $ · sessions"; cabeçalho "Implementation" com "$190.00"; linha "Failure analysis" com "$38.70" e "· 34"; a barra de `implement` tem largura `100%` e a de `plan`, 49/92.4. Nota presente quando `note` é texto, ausente com `null`.
  - `TokenMixPanel`: "Token mix by stage" / "Share of each stage’s tokens"; legenda Input / Cache write / Cache read / Output; a barra de Planning tem nome acessível "Planning: Input · 40 · 4%, Cache write · 180 · 18%, Cache read · 720 · 72%, Output · 60 · 6%"; "18%" e "72%" aparecem dentro dela, "4%" e "6%" não; tabela com colunas Stage / Cost / Sessions / $ / session e linha Planning "$49.00", "24", "$2.04".
  - `TokenMixPanel` com `total: 0` e custo `null`: sem "NaN", célula "—".
- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/pages/usage/panels.test.tsx`.
- [ ] **Step 3: Implementar.** Medidas do Figma:
  - Painel: `bg-surface`, borda `border-default`, raio 10, padding 18/20/20, gap 16; título `UI/14 Medium`, subtítulo `UI/12 Regular` secondary (gap 4); nota `UI/12 Regular` muted. Legenda: gap 14 entre itens, quadrado 8 px raio 2, gap 6.
  - Projeto: rótulo 170 px (nome `UI/13 Medium`, contagem `UI/12` muted), barra `flex: 1`, valor 150 px à direita (`Numeric/13 Medium` + % muted em 32 px); gap 16 entre colunas e 12 entre linhas. O nome vira `<button aria-label="Filter by {nome}">` sem moldura, com foco `--color-focus-ring`. Nome longo corta com reticências.
  - Pipeline: `StageLabel` + total `UI/13 Medium` secondary à direita (etapa fora de plan/implement/review: o nome cru no lugar do `StageLabel`); linhas com rótulo `Mono/12` em 150 px com reticências, barra `kind`, valor 118 px à direita com "· {sessions}" muted; gap 14 entre grupos, 6 entre linhas.
  - Mix: rótulo 110 px, barra `mix`, gap 12; linhas com gap 10. Tabela `<table>` de verdade: cabeçalho `UI/12 Medium` muted, células 13 px, colunas à direita de 90/80/90 px, borda superior por linha, padding vertical 8.
  - Tooltips: etapa e tipo, `"{nome} · {custo} · {% do total da barra}"`; no pipeline o % é do custo total do painel; no mix, `"{nome} · {tokens completos} · {%}"`.
  - Os painéis não podem ter `overflow: hidden` (cortaria o tooltip).
- [ ] **Step 4: Rodar e ver passar:** `npx vitest run src/pages/usage && npm run typecheck`.
- [ ] **Step 5: Commit** `feat: painéis de custo da tela Usage (PER-65)`

---

### Task 4: Tabela "Issues by cost"

**Files:**
- Create: `IssueCostTable.tsx`, `IssueCostTable.module.css`, `IssueCostTable.test.tsx`

**Interfaces:**
- Consumes: `StackedBar`, `stageTone`, formatos, `executionPath(ref)` e `PAGES` (`shell/pages`), `Link`/`useNavigate`.
- Produces: `IssueCostTable(p: { data: UsageIssuesResponse; periodLabel: string })` (`<section aria-label="Issues by cost">`)

- [ ] **Step 1: Testes que falham** (em `MemoryRouter`, com um `<output>` mostrando o `pathname`)
  - cabeçalho "Issues by cost", "2 of 24 · last 14 days" (a fixture tem 2 itens) e link "View all issues →" com `href` `/executions`.
  - colunas, em ordem: Issue, Cost by stage, Cost, Sessions, Rounds, Fixes, Questions, What drove the cost.
  - ATL-142: "$58.40", "4.1× median", célula de custo com `data-outlier="true"`, "41", "3", "6", "2" e "5 red-test fix attempts; 3 review rounds". COM-94: `data-outlier="false"` e sem "× median".
  - escala: a barra de ATL-142 tem `width: 100%` e a de COM-94, 15.6/58.4, num trilho de 136 px.
  - clicar na linha ou no link "ATL-142" leva a `/executions/ATL-142`, com uma entrada só no histórico.
  - issue com `title: null`, custo `null` e `drivers: []`: mostra o identificador, "—", sem "NaN" nem "null".
- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/pages/usage/IssueCostTable.test.tsx`.
- [ ] **Step 3: Implementar.** `<table>` com `table-layout: fixed` e `min-width: 1100px` num contêiner com `overflow-x: auto`. Colunas 260/140/104/64/60/48/72/resto, vão 16, padding lateral 20; linha com padding vertical 12 e borda superior. Identificador `Mono/12` muted sobre o título `UI/13 Medium` com reticências; números `Numeric/13 Medium` tabulares à direita; drivers `UI/12` secondary, com quebra de linha. Outlier: custo e "N× median" em `--color-status-attention`. A linha navega no `onClick`; o acesso por teclado e o ctrl+clique ficam no `Link` do identificador/título, que faz `stopPropagation`.
- [ ] **Step 4: Rodar e ver passar:** `npx vitest run src/pages/usage && npm run typecheck`.
- [ ] **Step 5: Commit** `feat: tabela de issues por custo da Usage (PER-65)`

---

### Task 5: `UsagePage`, estados e docs

**Files:**
- Modify: `frontend/src/pages/usage/UsagePage.tsx` (substitui o `EmptyPage`)
- Create: `UsagePage.module.css`, `UsagePage.test.tsx`
- Modify: `docs/architecture.md` (item do front, onde fala de `pages/`, perto da linha 171)

**Interfaces — Consumes:** tudo das Tasks 1 a 4; `useFilterParams({ defaultPeriod: "14d", presets: ["today", "week", "14d"] })`, `FilterBar`, `Select`, `PeriodPicker`, `EmptyState`, `Alert`, `Button`.

- [ ] **Step 1: Testes que falham** (`AuthProvider` + `MemoryRouter` em `/usage…`; `fetch` simulado por caminho)
  - `renders the screen`: `h1` "Usage"; "Where the factory’s estimated cost goes: by project, pipeline stage and session. Tests are not counted."; os quatro cards; as três regiões de painel; "Issues by cost"; o `summary` da fixture; rodapé "cost is the estimate at API prices recorded per session; with a Claude subscription it is not the amount billed. Outlier = more than 2× the median issue. run_tests is not counted." e nenhum "Illustrative data".
  - `no generated text when null`: `summary` e notas `null` → as frases não aparecem.
  - `loading`: `fetch` pendente → `getByRole("status")` com "Loading usage…" e os filtros visíveis.
  - `filters live in the URL`: escolher "Atlas" em Project → URL `?project=p-atlas` e `fetch` com `project=p-atlas`; a opção de épica aparece como "PER-11 · Criar GUI"; "Today" → `period=today`.
  - `options survive a filter change`: enquanto a nova query carrega, o select Project mostra "Atlas", e não "p-atlas".
  - `click on a project`: "Filter by Atlas" → `?project=p-atlas`.
  - `empty period`: `by_kind`, `by_project` e `token_mix` `[]`, issues `total: 0` → "No sessions in this period", cards presentes, sem painéis e sem tabela.
  - `no match`: o mesmo com `?project=p1&type=Bug&period=today` → "No sessions match these filters"; "Clear filters" deixa a URL em `?period=today`.
  - `error on first load`: 500 → `role="alert"` com "Couldn't load usage data." e "Retry", que busca de novo e mostra a tela.
  - `error while polling`: com `vi.useFakeTimers`, dados na tela e o polling seguinte 500 → Alert e dados juntos.
- [ ] **Step 2: Rodar e ver falhar:** `npx vitest run src/pages/usage/UsagePage.test.tsx`.
- [ ] **Step 3: Implementar.** Ordem: título, `FilterBar`, Alert (se `failed`; tone `danger`, texto acima), depois "Loading usage…" (sem dados e sem falha) ou o conteúdo: cards, resumo (`UI/13 Regular` secondary), painel de projetos, linha com os dois painéis (grade `1fr 1fr`, gap 16, mesma altura), tabela, rodapé (`UI/12 Regular` muted). Gap de 20 entre blocos (já vem do `.content` da casca, se a página devolver um fragmento). Vazio = `usage.token_mix.length === 0`; título conforme haja `project`, `type` ou `epic` ativo. Descrições do `EmptyState`: "Costs show up here once the factory runs a session." e "Try other filters or a longer period.". "Clear filters" faz um único `setSearchParams`/`navigate` só com o período atual (ver Review Focus 5). Guarde as últimas `options` recebidas num `useRef` para os selects não perderem rótulos durante a carga.
- [ ] **Step 4: Rodar e ver passar:** `npx vitest run src/pages/usage src/shell`. Esperado: PASS (`AppLayout.test.tsx` responde 404 a `/api/usage`; o `h1` precisa continuar lá).
- [ ] **Step 5: Conferir com o Figma.** Com um `vite.config` temporário fora do git, que importe o do projeto e responda `/api/usage*`, `/api/header` e `/api/health` com as fixtures, rode `npx vite --config <temp> --port 5165 --strictPort`, capture `/usage` em 1440 px e compare com o screenshot de `237:5303` (ordem, medidas, cores, barras, tooltip não cortado). Encerre só o processo que você abriu e apague o config. Sem navegador headless na máquina, registre na PR que a conferência visual não foi feita.
- [ ] **Step 6: Docs.** Em `docs/architecture.md`, uma frase: a Usage (PER-65) lê `/api/usage` e `/api/usage/issues`, filtros na URL, barras em CSS em `pages/usage/StackedBar`.
- [ ] **Step 7: Suíte do front e build:** `cd /home/joaov/projects/sf-wt/per-65/frontend && npm test && npm run build`. Esperado: tudo verde. O back não muda; não precisa rodar a suíte Python.
- [ ] **Step 8: Commit** `feat: tela Usage (PER-65)`. Na descrição da PR, inclua as decisões 1 a 3.
