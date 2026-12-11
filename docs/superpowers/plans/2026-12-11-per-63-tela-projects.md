# Tela Projects (PER-63) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a página provisória de `/projects` pela lista de cards por projeto, com filtros na URL e os dados de `GET /api/projects`.

**Architecture:** Só front; a API já entrega tudo (PER-77). `ProjectsPage` faz polling de `/api/projects`, reusa os componentes base da PER-56 e desenha um `ProjectCard` por item. O que é só desta tela fica em `frontend/src/pages/projects/`.

**Tech Stack:** React 19, react-router 8, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** [PER-63](https://linear.app/joao-vitor-zanardo/issue/PER-63/gui-tela-projects-cards-dos-projetos); Figma `eLOI66VDQzsrco0jfPR90Q`, conteúdo `117:606`, cards `189:4815`/`189:4915`/`189:5011`, hover `189:4780`.

## Global Constraints

- Worktree `/home/joaov/projects/sf-wt/per-63`, branch `feat/per-63-tela-projects`; caminhos absolutos; não criar outro worktree.
- PER-58, PER-65 e PER-66 rodam em paralelo: só criar/alterar arquivos em `frontend/src/pages/projects/` e a linha de `docs/architecture.md` da Task 3. Não mexer em `components/`, `shell/`, `api/` nem no back.
- Textos da UI em inglês; comentários, docs e commits em português. Nenhum hex fora de `tokens.css` (há teste).
- Não aparecem: "Export projects", "Sample data", "Illustrative data".
- Vite na porta 5163 (`npm run dev -- --port 5163 --strictPort`).
- Durante a task, rodar só o teste afetado; suíte do front e build no fim. Back não muda: não rodar a suíte Python.
- Commits `<tipo>: <descrição> (PER-63)` com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisões tomadas

1. **Período padrão "Last 14 days"** (como no Figma), e não o `week` da API; o front sempre manda `period`.
2. **Status da última atividade usa o `StatusPill`**: merged aparece como "Merged" (não "Completed"), como nas outras telas. Estado sem pill (`idle`, `legacy`, `null`) vira "—".
3. **Ordenação:** a API só ordena por tokens. "Sort by: Token usage ↓" é um botão que alterna ↓/↑; `?sort=asc` na URL, invertendo a lista no front.
4. **Busca no front**, sobre os cards já carregados (nome ou chave, sem diferenciar maiúsculas), com `?q=` na URL via `replace`. Não manda `q` para a API: com ~5 projetos é instantâneo e separa "nenhum projeto" de "sem resultado".
5. **Rótulo da taxa de falha segue o período:** "today", "last 7 days", "last 14 days", "Dec 1 – Dec 7". Sem execuções: "no runs". Sem Temporal: "—".
6. **Tempo relativo** usa `formatRelative` do kit ("2m ago"), não o "2 min ago" do mock.
7. **Tokens** com duas casas em milhões ("12.40M"), como o mock; zero é "0". O `formatTokens` compartilhado não muda.
8. **"Needs you" não é link:** o protótipo leva à execução, mas a API não diz qual issue espera resposta.
9. **Rodapé** aponta para `https://linear.app`, que abre o workspace logado, sem requisição extra.
10. **`Sparkline` fica na pasta da tela**; só ela usa. Dias com custo `null` são pulados.
11. **Setup guide:** `https://github.com/joaovitorzanardo/software-factory#setup`.
12. **Temporal fora / `truncated`:** `Alert` persistente no topo, seguindo a tabela de APIs da issue.

## Review Focus

- Digitar rápido na busca não pode perder letras (o router atualiza a URL em transição): o campo usa estado local. Teste na Task 2.
- Trocar o filtro e a carga falhar: não mostrar cards do filtro antigo como se fossem do novo. Teste na Task 2.
- Falha de um polling com dados já carregados: cards continuam, com aviso. Teste na Task 2.
- `failures`/`running`/`queued` nulos e projeto sem atividade, descrição ou chave: sem "null"/"NaN". Teste na Task 1.
- Série de custo com `null` ou toda zero: SVG sem `NaN`. Teste na Task 1.

---

### Task 1: Card do projeto

**Files:**
- Create: `frontend/src/pages/projects/types.ts`, `format.ts`, `Sparkline.tsx`, `ProjectCard.tsx`, `ProjectCard.module.css`
- Test: `frontend/src/pages/projects/format.test.ts`, `Sparkline.test.tsx`, `ProjectCard.test.tsx`

**Interfaces:**
- Consumes: `formatCost`, `formatTokens`, `formatRelative` (`components/format`); `StatusCell` (`components/StatusPill`); `parseDay`, `PeriodValue` (`components/useFilterParams`); `PAGES`, `executionPath` (`shell/pages`).
- Produces:

```ts
// types.ts
export type ProjectCardData = {
  id: string; name: string; prefix: string | null; description: string | null;
  tokens: { total: number; cost_usd: number | null };
  cost_series: { date: string; cost_usd: number | null }[];
  cost_7d_usd: number | null;
  executions: { total: number; completed: number };
  failures: { count: number; rate: number | null; previous_rate: number | null; trend: "up" | "down" | "flat" | null } | null;
  running: number | null; queued: number | null; needs_you: boolean;
  last_activity: { identifier: string; title: string; state: string | null; at: string } | null;
};
export type ProjectsResponse = {
  items: ProjectCardData[]; options: { types: string[] }; temporal_available: boolean; truncated: boolean;
};
// format.ts
export function tokensLabel(total: number): string;
export function periodLabel(value: PeriodValue): string;       // título da lista
export function comparisonLabel(value: PeriodValue): string;   // taxa de falha
export function failureDetail(failures: ProjectCardData["failures"], period: PeriodValue): string;
// componentes
export function Sparkline(props: { series: ProjectCardData["cost_series"] }): JSX.Element | null;
export function ProjectCard(props: { project: ProjectCardData; period: PeriodValue; now: Date }): JSX.Element;
```

- [ ] **Step 1: Instalar dependências** — `cd /home/joaov/projects/sf-wt/per-63/frontend && npm ci` (o worktree não tem `node_modules`).

- [ ] **Step 2: Escrever os testes que falham**

```ts
// format.test.ts
it.each([[12_400_000, "12.40M"], [999_996, "1.00M"], [82_410, "82.4K"], [950, "950"], [0, "0"]])("tokensLabel %d", (n, t) => expect(tokensLabel(n)).toBe(t));

const range = { period: "range", from: "2026-12-01", to: "2026-12-07" } as const;
it("rótulos do período", () => {
  expect(periodLabel({ period: "14d" })).toBe("Last 14 days");
  expect(periodLabel(range)).toBe("Dec 1 – Dec 7");
  expect(comparisonLabel({ period: "today" })).toBe("today");
  expect(comparisonLabel({ period: "week" })).toBe("last 7 days");
  expect(comparisonLabel({ period: "14d" })).toBe("last 14 days");
  expect(comparisonLabel(range)).toBe("Dec 1 – Dec 7");
});

it("failureDetail", () => {
  const f = (rate: number | null, trend: "up" | "down" | "flat" | null) => failureDetail({ count: 1, rate, previous_rate: null, trend }, { period: "week" });
  expect(f(0.032, "down")).toBe("3.2% ↓ · last 7 days");
  expect(f(0.24, "up")).toBe("24% ↑ · last 7 days");
  expect(f(0.24, "flat")).toBe("24% · last 7 days");
  expect(f(0.24, null)).toBe("24% · last 7 days");
  expect(f(null, null)).toBe("no runs");
  expect(failureDetail(null, { period: "week" })).toBe("—");
});
```

```tsx
// Sparkline.test.tsx — helper: serie(...custos) monta 7 pontos com datas 2026-12-05..11
it("desenha linha, área e ponto final", () => {
  const { container } = render(<Sparkline series={serie(0, 1, 2, 3, 4, 5, 6)} />);
  expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  expect(container.querySelectorAll("path")).toHaveLength(2);
  expect(container.querySelectorAll("circle")).toHaveLength(1);
});
it.each([[[0, 0, 0, 0, 0, 0, 0]], [[null, 1, null, 2, null, null, null]]])("sem NaN: %j", (custos) => {
  const { container } = render(<Sparkline series={serie(...custos)} />);
  expect(container.querySelectorAll("path")).toHaveLength(2);
  expect(container.innerHTML).not.toContain("NaN");
});
it("menos de dois custos conhecidos não desenha nada", () => {
  const { container } = render(<Sparkline series={serie(null, null, null, 3, null, null, null)} />);
  expect(container).toBeEmptyDOMElement();
});
```

```tsx
// ProjectCard.test.tsx — base: Atlas, id "p 1", ATL, 12_400_000 tokens, cost_7d_usd 86.4, 624/596,
// failures {20, 0.032, 0.04, "down"}, running 1, queued 12, needs_you false,
// last_activity {ATL-142, "Add workspace permissions", "running", 2 min antes de now}.
// render dentro de MemoryRouter, period {period:"week"}.
it("mostra as quatro métricas", () => {
  for (const t of ["Atlas", "ATL", "12.40M", "$86.40", "624", "596 completed", "20", "3.2% ↓ · last 7 days", "12 queued", "Running", "2m ago"])
    expect(screen.getByText(t)).toBeInTheDocument();
});
it("links", () => {
  expect(screen.getByRole("link", { name: "Open project → Atlas" })).toHaveAttribute("href", "/projects/p%201");
  expect(screen.getByRole("link", { name: "ATL-142 · Add workspace permissions" })).toHaveAttribute("href", "/executions/ATL-142");
});
it("Needs you só com pergunta aberta", …);           // ausente na base; presente com needs_you: true
it("falha subindo fica em vermelho", …);              // trend "up": texto da taxa com data-trend="up"; "down": sem o atributo
it("dados nulos", () => {                             // failures/running/queued/description/prefix/last_activity/cost_7d_usd nulos
  // textos: "No activity yet"; container sem "null", "undefined" e "NaN"; Failed runs e Running now mostram "—"
});
```

- [ ] **Step 3: Rodar e ver falhar** — `npx vitest run src/pages/projects` → FAIL (módulos inexistentes).

- [ ] **Step 4: Implementar `types.ts`, `format.ts` e `Sparkline.tsx`**

`tokensLabel`: a partir de 999.950, `(n/1e6).toFixed(2)+"M"`; abaixo, `formatTokens(n, "compact")`; 0 → "0". Percentual com no máximo uma casa, sem ".0". Datas com `Intl` en-US `{month:"short", day:"numeric"}` sobre `parseDay`.

`Sparkline`: SVG 84×11, `overflow="visible"`. Ponto `i` da série (de 7): `x = i * 84 / (n - 1)`; `y = 8 * (1 - custo / máximo)`, com `y = 8` quando o máximo é 0; nulos são pulados. Área: da linha até `y=11`, `fill: var(--color-status-success-bg)`. Linha: `stroke: var(--color-brand-accent)`, 1.5, pontas e junções redondas. Círculo `r=2` no último ponto.

- [ ] **Step 5: Implementar `ProjectCard.tsx` e o CSS** (medidas do Figma)

`<article>` com `position: relative`; o card inteiro é clicável pelo `::after` (`inset: 0`) do link "Open project →" (nome acessível `aria-label={`Open project → ${name}`}`, para conter o texto visível). O link da atividade tem `position: relative; z-index: 1`. Nada de `onClick` no article.

| Parte | Valor |
|---|---|
| Card | `color/bg/surface`, borda 1px `border-default`, raio `radius-lg`, altura mínima 208, padding lateral 24 (borda inclusa) |
| Hover e `:focus-within` | fundo `bg-raised`, borda `border-hover`, "Open project →" em `text-primary` |
| Nome | `h3`, 16 Semi Bold, topo 16; chave: 12 Medium `text-secondary` em `bg-badge`, raio 4, altura 21, mínimo 42 de largura, 16px à direita |
| "Needs you" | 12 Medium `status-attention` em `bg-raised`, padding 4/8, raio 6, à esquerda do link |
| "Open project →" | 13 Medium `brand-accent` |
| Descrição | 12 Regular `text-secondary`, topo 48, uma linha com reticências (linha reservada mesmo vazia) |
| Divisórias | 1px `border-divider` em 77 e 175 |
| Métricas | grid `256fr 280fr 280fr 304fr`; colunas 2–4 com padding-left 24 e traço vertical de 62px; rótulo 12 Medium `text-secondary` (topo 90), valor `numeric-24-semi-bold` (topo 109), detalhe 12 Regular (topo 145) |
| Custo | sparkline, 10px, `$86.40` em 12 Semi Bold `text-primary` + ` · 7-day cost`. `$86.40` em elemento próprio |
| Falha | `data-trend="up"` no detalhe só quando `trend === "up"` → `status-danger` |
| Rodapé | "Latest activity" 12 Regular; "ATL-142 · título" 12 Medium `text-primary` com reticências; `StatusCell` e tempo à direita. Sem atividade: "No activity yet" |

Rótulos: "Token usage", "Total runs", "Failed runs", "Running now". `running`/`queued` nulos: "—" no valor e no detalhe. Foco visível com `color-focus-ring` nos dois links.

- [ ] **Step 6: Rodar e ver passar** — `npx vitest run src/pages/projects src/styles` → PASS; `npm run typecheck` sem erros.

- [ ] **Step 7: Commit** — `feat: card de projeto da tela Projects (PER-63)`

---

### Task 2: Página com filtros, polling e estados

**Files:**
- Create: `frontend/src/pages/projects/useProjectFilters.ts`, `frontend/src/pages/projects/ProjectsPage.module.css`
- Modify: `frontend/src/pages/projects/ProjectsPage.tsx`
- Test: `frontend/src/pages/projects/ProjectsPage.test.tsx`

**Interfaces:**
- Consumes: tudo da Task 1; `useFilterParams`, `FilterBar`, `Select`, `PeriodPicker`, `Alert`, `EmptyState`, `Button`, `ExternalLinkButton`, `PILL_LABELS` (`components/`); `apiGet`, `UnauthorizedError` (`api/client`); `usePolling`; `useAuth().authEpoch`.
- Produces: `ProjectsPage()` (a rota em `App.tsx` já existe) e

```ts
export function useProjectFilters(): {
  filters: Filters; query: URLSearchParams;          // do useFilterParams: defaultPeriod "14d", presets today/week/14d, states = chaves de PILL_LABELS
  setFilter; setPeriod;                              // repassados do useFilterParams
  search: string; setSearch(text: string): void;     // ?q=
  ascending: boolean; toggleSort(): void;            // ?sort=asc
  clear(): void;                                     // apaga q, state e type; mantém período e sort
};
```

- [ ] **Step 1: Escrever os testes que falham.** Fetch simulado por URL (`/api/projects?…`), `AuthProvider` + `MemoryRouter` e um `<output data-testid="url">` com `useLocation().search`. Fixture com três projetos: Atlas 12.4M, Commerce 7.44M, Infrastructure 4.96M, `options.types: ["Bug", "Feature"]`.

| Teste | Afirma |
|---|---|
| carrega os cards | chama `/api/projects?period=14d`; h1 "Projects", "3 projects", "Usage and runs · Last 14 days", "Updated just now"; três `article` |
| textos fora | `queryByText` nulo para "Export projects", "Sample data" e /Illustrative data/ |
| singular | um item → "1 project" |
| carregando | fetch pendente → `role="status"` com nome "Loading projects", h1 já visível |
| filtros na URL | escolher Status "Failed" e Type "Bug" → URL e fetch com `state=failed&type=Bug`; "This week" → `period=week` |
| abre pela URL | `/projects?q=comm&sort=asc&period=week` → só Commerce, campo com "comm", botão "Sort by: Token usage ↑" |
| busca rápida | `userEvent.type` de "infrastructure" → campo com o texto inteiro, URL `q=infrastructure`, "1 project", nenhum fetch novo |
| busca pela chave | "com" acha Commerce pelo prefixo `COM` num fixture chamado "Loja" |
| sort | clicar no botão inverte a ordem dos `article` e põe `sort=asc`; clicar de novo remove |
| sem resultado | busca "zzz" → "No projects match"; "Clear filters" limpa campo e URL e os três voltam |
| filtro sem resultado | `?state=failed` com `items: []` → "No projects match" |
| nenhum projeto | `items: []` sem filtro → "Connect your first project" e link "Read setup guide" para `https://github.com/joaovitorzanardo/software-factory#setup` |
| erro na 1ª carga | 500 → alerta "Couldn't load projects"; "Retry" refaz e mostra os cards |
| erro no polling | 2ª carga falha (timers falsos, 30 s) → cards continuam e aparece "Couldn't refresh projects" |
| filtro novo com erro | carga ok, trocar Type, 500 → nenhum `article`; "Couldn't load projects" |
| 401 | sem alerta de erro da página (o aviso de login é da casca) |
| Temporal fora | `temporal_available: false` → "Can't reach Temporal" |
| truncated | `true` → "Some runs aren't counted" |
| rodapé | link "Issue tracking powered by Linear ↗" → `https://linear.app`, `target="_blank"`, `rel="noopener noreferrer"` |

- [ ] **Step 2: Rodar e ver falhar** — `npx vitest run src/pages/projects/ProjectsPage.test.tsx` → FAIL.

- [ ] **Step 3: Implementar `useProjectFilters`**

`search` é estado local iniciado da URL; `setSearch` atualiza o estado e grava `q` com `replace: true` (forma funcional do `setSearchParams`; vazio remove). Para voltar/avançar, "Clear filters" e link da sidebar: um efeito em `location.key` copia o `q` da URL para o estado quando `useNavigationType() !== "REPLACE"`. `toggleSort` e `clear` gravam como push.

- [ ] **Step 4: Implementar `ProjectsPage`**

Polling a cada 30 s, com `deps: [query.toString(), authEpoch]`. O `load` devolve `{ key: query.toString(), body, at: new Date() }`, para saber a qual filtro os dados pertencem:

- `data.key !== query.toString()` e sem erro: mantém os cards com `aria-busy="true"` e opacidade 0.6; o resumo continua com o período atual da URL.
- com erro que não é `UnauthorizedError`: se `data.key` é o atual → Alert `attention` "Couldn't refresh projects" / "Showing the last loaded data." acima dos cards; senão → só Alert `danger` "Couldn't load projects" / "Check that the factory API is running." Nos dois, ação `Button` small "Retry" → `reload`.
- sem dados e sem erro: três placeholders de card (208px, `bg-surface`, raio 8) dentro de `role="status"` `aria-label="Loading projects"`.
- `UnauthorizedError` sem dados: só cabeçalho e filtros.
- `body.items` vazio e sem `filters.state`: "Connect your first project" / "Link a GitHub repo in a Linear project's Resources and add a .factory.toml with test_command.", centralizado. Com `state`, ou busca sem resultado: "No projects match" / "Try a different search or clear the filters." + `Button` "Clear filters".
- `!temporal_available`: Alert `attention` "Can't reach Temporal" / "Failed, running and queued counts are unavailable." `truncated`: Alert `info` "Some runs aren't counted" / "There are too many runs in this period. Choose a shorter one."

Layout (Figma `117:621`): coluna com gap 20. Cabeçalho de 72px: h1 24 Semi Bold (topo 17), subtítulo 12 Regular `text-secondary` "Token usage and execution health, grouped by project."; à direita, no topo, `Updated ${formatRelative(data.at, agora)}`, só depois da 1ª carga. `FilterBar` com campo de busca (`type="search"`, `aria-label="Search projects"`, placeholder "Search projects…", 235×44, `bg-raised`, borda `border-default`, raio 6, 12px), os dois `Select` ("Status"/"All statuses", "Type"/"All types") e o `PeriodPicker`. Linha da lista de 32px: `h2` 16 Semi Bold, resumo 12 Regular, botão de sort 12 Medium `text-secondary` à direita. Cards com gap 16. Rodapé 12 Regular `text-secondary`, link alinhado à direita.

- [ ] **Step 5: Rodar e ver passar** — `npx vitest run src/pages/projects src/shell src/App.test.tsx src/styles` → PASS (a casca testa o h1 de `/projects`); `npm run typecheck` sem erros.

- [ ] **Step 6: Commit** — `feat: tela Projects com filtros, polling e estados (PER-63)`

---

### Task 3: Documentação e conferência visual

**Files:**
- Modify: `docs/architecture.md` (na árvore de `frontend/src`, uma linha nova logo após a de `pages/`)

- [ ] **Step 1: Documentar** — linha curta: `projects/` (PER-63) lista os cards de `/api/projects`; busca e ordenação são feitas no front (`?q=`, `?sort=asc`), os demais filtros vão à API; período padrão 14 dias.

- [ ] **Step 2: Conferir no navegador** — Vite na 5163, a 1440px de largura, com `/api/*` simulado no Playwright (Chromium já está em `~/.cache/ms-playwright`; script no scratchpad, sem dependência no `package.json`). Dados dos três cards do Figma. Comparar com o screenshot de `117:606` e verificar: clique no meio do card abre `/projects/<id>`; clique na atividade abre `/executions/<identifier>`; hover; "Needs you"; taxa em vermelho; estado vazio; título longo com reticências. Encerrar só o Vite desta task.

- [ ] **Step 3: Fechamento** — `npm test` e `npm run build` em `frontend/` → tudo passa. `git status` sem arquivos soltos (inclusive `frontend/dist`).

- [ ] **Step 4: Commit** — `docs: tela Projects na arquitetura (PER-63)`
