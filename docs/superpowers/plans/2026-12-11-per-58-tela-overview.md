# Tela Overview (PER-58) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar a página provisória de `/` pela Overview real: "Needs you", três cards da semana, issues ativas e os estados de workspace novo, sem webhook e Temporal fora do ar.

**Architecture:** `OverviewPage` consulta `GET /api/overview` e `GET /api/health` com `usePolling` e escolhe o que mostrar. Tudo que é só desta tela fica em `frontend/src/pages/overview/`: funções puras em `overview.ts`, peças visuais em componentes pequenos. Reusa `Alert`, `EmptyState`, `KpiCard`, `IssueTable`, `StageLabel` e `Button`. O backend não muda.

**Tech Stack:** React 19, react-router 8, TypeScript, CSS Modules, Vitest + Testing Library. Nenhuma dependência nova.

**Spec:** https://linear.app/joao-vitor-zanardo/issue/PER-58 (sem spec em arquivo; as escolhas estão em "Decisões tomadas").

**Figma** (fileKey `eLOI66VDQzsrco0jfPR90Q`): Overview `172:4149`, Question card `122:2333`, workspace novo `144:3678`, sem webhook `144:4235`, Temporal fora `312:5088` (frame v3 atual; o `144:3954` citado na issue é o antigo). Antes de `get_design_context`, ler o recurso MCP `skill://figma/figma-design-to-code/SKILL.md`.

## Global Constraints

- Trabalhar só em `/home/joaov/projects/sf-wt/per-58`, branch `feat/per-58-tela-overview`. Não criar worktree nem usar `git stash`.
- UI em inglês; comentários, docs e commits em português. Commit `<tipo>: <descrição> (PER-58)` terminando em `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Cores, fontes, espaços e raios só por `var(--…)` de `styles/tokens.css`; hex só naquele arquivo. Valor sem token (14px, 10px de raio) vai em px, como em `KpiCard.module.css`.
- O front só fala com `/api/*`. `expires_soon`, `reason_text`, `merge_approval` e `answerable` vêm da API; não recalcular o limiar de 24h.
- Figma é a referência visual, exceto o rodapé "Illustrative data · …", que não entra.
- Uma tela não importa de outra; não mudar `package.json`, `App.tsx` nem a casca (tasks paralelas).
- Âmbar (`--color-status-attention`) só para o que espera a pessoa; links usam `--color-brand-accent`.
- Comandos de front rodam em `/home/joaov/projects/sf-wt/per-58/frontend`. Vite, se preciso, só na porta 5158.
- Textos fixos (copiar exatamente):
  - Workspace novo: `Connect your first project` / `Link a GitHub repo in a Linear project's Resources and add a .factory.toml with test_command.` / `Read setup guide` → `https://github.com/joaovitorzanardo/software-factory/blob/main/README.md#setup`
  - Sem webhook: `No events from Linear` / `No webhook received in the last 24h. Check the webhook URL and that it subscribes to Issues and Comments.` / `Check webhook` → `https://github.com/joaovitorzanardo/software-factory/blob/main/README.md#webhook-do-linear`
  - Temporal fora: `Can't reach Temporal` / `Workflows aren't starting. Webhooks will be retried by Linear.` / `Retry`
  - Needs you: `Questions the factory posted in Linear. It waits up to 7 days for a reply.`; com Temporal fora, `Questions the factory posted in Linear. Answering and approving need Temporal, so they are off until the connection is back.`
  - Tabela com Temporal fora: `Active issues unavailable` / `Active issues are unavailable while Temporal is unreachable.`; card: valor `—`, detalhe `Live state unavailable`

## Decisões tomadas

1. **Sem webhook em 24h, mas com trabalho na tela** (para o usuário revisar). O mock troca a tela inteira pelo Empty state, o que num fim de semana quieto esconderia perguntas abertas e issues rodando. O Empty state só aparece quando não há pergunta nem issue ativa; havendo, os mesmos textos viram um `Alert` âmbar sobre o layout normal.
2. **"Answer" e "Approve merge" até a PER-62** (revisar). Ficam visíveis e, por ora, abrem o detalhe da execução. Com Temporal fora ficam desabilitados (frame `312:5088`). Pergunta órfã (`answerable: false` com Temporal ok) não mostra botões (PER-75).
3. **Textos do Alert de Temporal:** os da issue, não os do frame `312:5088`; do frame vêm o layout, o card em `—` e o estado vazio da tabela.
4. **Número do card "Active issues" ≠ contador da tabela** (revisar). O card usa `cards.active_issues` (issues com run aberto em algum momento dos 7 dias); a tabela conta as ativas agora. A issue mapeia assim e o mock os mostra iguais. Não mudamos a API.
5. **Prioridade:** Temporal fora mostra o Alert sempre; abaixo dele, workspace novo vence o resto; o aviso de webhook só aparece com Temporal ok, porque sem ele não dá para saber se há issue ativa.
6. **Temporal fora** = `health.temporal == "unreachable"` **ou** `overview.temporal_available == false`.
7. **Polling de 30 s, sempre ligado.** `/api/overview` pode levar 20 s com o Temporal lento e `usePolling` aborta a chamada anterior: um intervalo curto nunca carregaria. Não para sem issue rodando, porque perguntas novas precisam aparecer. A tela consulta `/api/health` por conta própria (a casca já consulta), para o Retry funcionar sem mexer na casca.
8. **Listas completas:** todas as perguntas e todas as issues ativas (o mock corta em 4 e 5 por ser ilustrativo). "View all N →" leva a `/executions?state=waiting`.
9. **Tempo:** espera com duas unidades a partir de 1 dia (`6d 19h`, `2d`); timeout só com a maior unidade (`5h`, `4d`), para caber na coluna.
10. **Delta dos cards** calculado no front a partir de `current`/`previous`. Igual: `same as last week`. Sem base (null, ou custo anterior 0): sem linha.
11. **Erro da API** (não previsto na issue): `Alert` vermelho `Can't load the overview` / `The factory API didn't respond. Retrying every 30 seconds.` / `Retry`, mantendo os últimos dados. Em 401 não aparece: o `AuthNotice` da casca já pede login.
12. **Título `h1`** "Overview" só para leitor de tela: o Figma não tem título no conteúdo (só o breadcrumb).
13. **Botões dos Empty states sem "↗"**, como no Figma: `ExternalLinkButton` ganha `arrow?: boolean` (default `true`).

## Review Focus

- Pergunta com prazo já vencido e ainda aberta (`expires_at` no passado): mostrar `timing out now`, nunca tempo negativo. → Task 1
- Custo da semana `null` ou semana anterior zerada: `—` ou sem delta, nunca `NaN%`/`Infinity%`. → Task 1
- Pergunta sem `title`, `reason_text` ou `stage` (issue sem backfill, motivo desconhecido): a linha continua legível, sem "null". → Task 2
- API cai depois de a tela carregar: os dados ficam e aparece o Alert, sem voltar ao esqueleto. → Task 3
- `/api/health` falha e `/api/overview` responde: a tela abre normal, sem esqueleto eterno. → Task 3

---

### Task 1: Tipos e funções puras

**Files:**
- Create: `frontend/src/pages/overview/types.ts`, `frontend/src/pages/overview/overview.ts`
- Test: `frontend/src/pages/overview/overview.test.ts`

**Interfaces:**
- Consumes: `IssueExpandedData`, `HealthResponse` (`api/types.ts`); `formatCost` (`components/format.ts`).
- Produces, em `types.ts`:

```ts
export type NeedsYouItem = {
  identifier: string;
  issue_id: string;
  title: string | null;
  stage: string | null;
  waiting_since: string | null;
  text: string | null;
  reason_text: string | null;
  expires_at: string | null;
  expires_soon: boolean;
  merge_approval: boolean;
  answerable: boolean;
};
type Pair<T> = { current: T; previous: T };
export type OverviewResponse = {
  needs_you: NeedsYouItem[];
  cards: {
    active_issues: Pair<number | null>;
    merges: Pair<number>;
    cost: Pair<{ cost_usd: number | null }>;
  };
  active: IssueExpandedData[];
  temporal_available: boolean;
};
```

- Produces, em `overview.ts`:

```ts
export type Delta = { detail?: string; trend?: "up" | "down" }; // encaixa nas props do KpiCard
export function waitingText(since: string | null, expiresAt: string | null, now: Date): string;
export function countDelta(current: number | null, previous: number | null): Delta;
export function costDelta(current: number | null, previous: number | null): Delta;
export function temporalDown(health: HealthResponse | null, overview: OverviewResponse | null): boolean;
export type WebhookNotice = "none" | "alert" | "empty";
export function webhookNotice(health: HealthResponse | null, overview: OverviewResponse | null): WebhookNotice;
```

- [ ] **Step 1: Instalar dependências**

Run: `npm ci` (o worktree não tem `node_modules`). Expected: termina sem erro e `git status` continua limpo, fora o plano.

- [ ] **Step 2: Escrever o teste que falha**

```ts
import type { HealthResponse } from "../../api/types";
import { costDelta, countDelta, temporalDown, waitingText, webhookNotice } from "./overview";
import type { OverviewResponse } from "./types";

const now = new Date("2026-12-10T12:00:00Z");

describe("waitingText", () => {
  it.each([
    ["2026-12-03T17:00:00Z", "2026-12-10T17:00:00Z", "waiting 6d 19h · times out in 5h"],
    ["2026-12-08T12:00:00Z", "2026-12-15T12:00:00Z", "waiting 2d · times out in 5d"],
    ["2026-12-08T09:00:00Z", "2026-12-15T09:00:00Z", "waiting 2d 3h · times out in 4d"],
    ["2026-12-10T11:48:00Z", "2026-12-10T12:30:00Z", "waiting 12m · times out in 30m"],
    ["2026-12-10T11:59:30Z", null, "waiting <1m"],
    ["2026-12-10T12:05:00Z", null, "waiting <1m"], // relógio adiantado
    ["2026-12-03T11:00:00Z", "2026-12-10T11:00:00Z", "waiting 7d 1h · timing out now"],
    [null, "2026-12-10T17:00:00Z", "times out in 5h"],
    [null, null, ""],
    ["invalid", "invalid", ""],
  ])("%s / %s", (since, expires, texto) => {
    expect(waitingText(since, expires, now)).toBe(texto);
  });
});

describe("deltas", () => {
  it("countDelta", () => {
    expect(countDelta(12, 9)).toEqual({ detail: "3 vs last week", trend: "up" });
    expect(countDelta(9, 12)).toEqual({ detail: "3 vs last week", trend: "down" });
    expect(countDelta(4, 4)).toEqual({ detail: "same as last week" });
    expect(countDelta(null, 4)).toEqual({});
    expect(countDelta(4, null)).toEqual({});
  });
  it("costDelta", () => {
    expect(costDelta(94, 100)).toEqual({ detail: "6% vs last week", trend: "down" });
    expect(costDelta(150, 100)).toEqual({ detail: "50% vs last week", trend: "up" });
    expect(costDelta(100.1, 100)).toEqual({ detail: "same as last week" }); // arredonda para 0%
    for (const [a, b] of [[10, 0], [10, null], [null, 10]] as const) expect(costDelta(a, b)).toEqual({});
  });
});

describe("estados", () => {
  const saude = (temporal: "ok" | "unreachable", recent: boolean): HealthResponse => ({
    temporal,
    linear_webhook: { last_received_at: null, recent },
    workspace: { projects: 1, new: false },
  });
  const visao = (extra: Partial<OverviewResponse> = {}): OverviewResponse => ({
    needs_you: [],
    active: [],
    temporal_available: true,
    cards: {
      active_issues: { current: 0, previous: 0 },
      merges: { current: 0, previous: 0 },
      cost: { current: { cost_usd: null }, previous: { cost_usd: null } },
    },
    ...extra,
  });
  const comPergunta = visao({ needs_you: [{} as OverviewResponse["needs_you"][number]] });

  it("temporalDown", () => {
    expect(temporalDown(saude("unreachable", true), visao())).toBe(true);
    expect(temporalDown(saude("ok", true), visao({ temporal_available: false }))).toBe(true);
    expect(temporalDown(saude("ok", true), visao())).toBe(false);
    expect(temporalDown(null, null)).toBe(false);
  });
  it("webhookNotice", () => {
    expect(webhookNotice(saude("ok", true), visao())).toBe("none");
    expect(webhookNotice(saude("ok", false), visao())).toBe("empty");
    expect(webhookNotice(saude("ok", false), comPergunta)).toBe("alert");
    expect(webhookNotice(saude("ok", false), visao({ active: [{} as OverviewResponse["active"][number]] }))).toBe("alert");
    expect(webhookNotice(saude("unreachable", false), visao())).toBe("none");
    expect(webhookNotice(null, visao())).toBe("none");
    expect(webhookNotice(saude("ok", false), null)).toBe("none");
  });
});
```

- [ ] **Step 3: Ver falhar** — Run: `npx vitest run src/pages/overview/overview.test.ts`. Expected: FAIL (módulo `./overview` não existe).
- [ ] **Step 4: Implementar** `types.ts` e `overview.ts` com as assinaturas acima. Tempo arredonda para baixo e percentual usa `Math.round`; a hora zerada some (`2d`, não `2d 0h`); horas e minutos têm só uma unidade.
- [ ] **Step 5: Ver passar** — mesmo comando, PASS; `npm run typecheck` sem erro.
- [ ] **Step 6: Commit** — `feat: regras de apresentação da Overview (PER-58)`

### Task 2: Peças visuais: `Panel`, `QuestionCard` e link sem seta

**Files:**
- Create: `frontend/src/pages/overview/Panel.tsx` + `Panel.module.css`, `frontend/src/pages/overview/QuestionCard.tsx` + `QuestionCard.module.css`
- Modify: `frontend/src/components/Button.tsx` (`ExternalLinkButton`)
- Test: `frontend/src/pages/overview/QuestionCard.test.tsx`, `frontend/src/components/Button.test.tsx`

**Interfaces:**
- Consumes: `NeedsYouItem`, `waitingText` (Task 1); `executionPath` (`shell/pages.ts`); `StageLabel`; `Button`.
- Produces:

```ts
// Seção com superfície, título h2 e link à direita.
export function Panel(props: { title: string; badge?: number; note: string; noteTone?: "secondary" | "muted"; link: { to: string; label: string }; children: ReactNode }): JSX.Element;
export function QuestionCard(props: { item: NeedsYouItem; now: Date; temporalDown: boolean; onAnswer: (item: NeedsYouItem) => void; onApproveMerge: (item: NeedsYouItem) => void }): JSX.Element;
// ExternalLinkButton ganha arrow?: boolean (default true)
```

- [ ] **Step 1: Escrever os testes que falham**

Em `Button.test.tsx`: `<ExternalLinkButton href="https://x.test" arrow={false}>Read setup guide</ExternalLinkButton>` → link com `textContent` exatamente `Read setup guide`.

```tsx
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { QuestionCard } from "./QuestionCard";
import type { NeedsYouItem } from "./types";

const now = new Date("2026-12-10T12:00:00Z");
const item: NeedsYouItem = {
  identifier: "COM-89", issue_id: "u1", title: "Fix checkout timeout", stage: "implement",
  waiting_since: "2026-12-08T12:00:00Z", text: "Mock or fix?", reason_text: "The analysis needs a decision",
  expires_at: "2026-12-15T12:00:00Z", expires_soon: false, merge_approval: false, answerable: true,
};
const onAnswer = vi.fn();
const onApproveMerge = vi.fn();
function montar(extra: Partial<NeedsYouItem> = {}, temporalDown = false) {
  return render(
    <MemoryRouter>
      <QuestionCard item={{ ...item, ...extra }} now={now} temporalDown={temporalDown} onAnswer={onAnswer} onApproveMerge={onApproveMerge} />
    </MemoryRouter>,
  );
}
const card = () => screen.getByTestId("question-card");

beforeEach(() => vi.clearAllMocks());

describe("QuestionCard", () => {
  it("shows the question and links to the execution", () => {
    montar();
    for (const t of ["COM-89", "The analysis needs a decision", "Implementation", "waiting 2d · times out in 5d"]) {
      expect(screen.getByText(t)).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "Fix checkout timeout" })).toHaveAttribute("href", "/executions/COM-89");
    expect(card()).not.toHaveAttribute("data-urgent");
  });
  it("is urgent when the API says so", () => {
    montar({ expires_soon: true });
    expect(card()).toHaveAttribute("data-urgent", "true");
  });
  it("calls onAnswer; no approve button without merge approval", async () => {
    montar();
    await userEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(onAnswer).toHaveBeenCalledWith(item);
    expect(screen.queryByRole("button", { name: "Approve merge" })).toBeNull();
  });
  it("approve merge comes before answer", async () => {
    montar({ merge_approval: true });
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Approve merge", "Answer"]);
    await userEvent.click(screen.getByRole("button", { name: "Approve merge" }));
    expect(onApproveMerge).toHaveBeenCalledTimes(1);
  });
  it("disables the actions while Temporal is down", () => {
    montar({ merge_approval: true, answerable: false }, true);
    for (const b of screen.getAllByRole("button")) expect(b).toBeDisabled();
    expect(screen.getAllByRole("button")).toHaveLength(2);
  });
  it("hides the actions of an orphan question", () => {
    montar({ merge_approval: true, answerable: false });
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
  it("stays readable without title, reason and stage", () => {
    const { container } = montar({ title: null, reason_text: null, stage: null });
    expect(screen.getByRole("link", { name: "COM-89" })).toBeInTheDocument();
    expect(screen.getByText("Mock or fix?")).toBeInTheDocument();
    expect(container).not.toHaveTextContent("null");
  });
});
```

- [ ] **Step 2: Ver falhar** — `npx vitest run src/pages/overview/QuestionCard.test.tsx src/components/Button.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implementar `ExternalLinkButton.arrow`**; o texto com `  ↗` segue o padrão.
- [ ] **Step 4: Implementar `QuestionCard`**

  Raiz `data-testid="question-card"` e `data-urgent="true"` só quando `expires_soon`. Título = `<Link>` com `::after` cobrindo a linha (`position: absolute; inset: 0`), e os botões com `position: relative; z-index: 1`: a linha toda é clicável sem handler na `div`. Sem `title`, o link mostra o identificador e o rótulo mono some. Segunda linha = `reason_text ?? text`.

  Medidas (Figma `122:2333`): flex, gap 16, padding 14/20, borda inferior `--color-border-default`; identificador `--font-mono-12-regular` secondary; bloco flexível (gap 2) com título `--font-ui-13-medium` primary e motivo `--font-ui-12-regular` secondary, ambos com reticências; tempo `--font-ui-12-regular` muted, `min-width: 200px`, à direita, sem quebra; botões gap 8, "Approve merge" `secondary` e "Answer" `primary`. Urgente: tempo em `--color-status-attention` e barra de 3px dessa cor na borda esquerda (`top: 0; bottom: -1px`). Foco do link com `--color-focus-ring`.

- [ ] **Step 5: Implementar `Panel`**

  `<section>` com fundo `--color-bg-surface`, borda 1px `--color-border-default`, raio 10px, `overflow: hidden`. Cabeçalho: flex, gap 10, padding 16/20/12; `h2` `--font-ui-16-semi-bold`; badge (se vier) `--font-ui-13-medium`, padding 1/8, raio 10px, texto `--color-status-attention` sobre a mesma cor a 16% (`color-mix`, como em `StatusPill`); nota flexível `--font-ui-13-regular` secondary (default) ou muted; `Link` `--font-ui-13-medium` em `--color-brand-accent`. O "Tint" do badge está deslocado no Figma: é erro do mock, não copiar.

- [ ] **Step 6: Ver passar** — mesmo comando, PASS; `npm run typecheck` sem erro.
- [ ] **Step 7: Commit** — `feat: Question card e painel da Overview (PER-58)`

### Task 3: `OverviewPage` com dados, estados, testes da casca e docs

**Files:**
- Modify: `frontend/src/pages/overview/OverviewPage.tsx`, `frontend/src/App.test.tsx`, `docs/architecture.md` (linha de `pages/`, ~171)
- Create: `frontend/src/pages/overview/OverviewPage.module.css`, `frontend/src/pages/overview/OverviewSkeleton.tsx` + `OverviewSkeleton.module.css`
- Test: `frontend/src/pages/overview/OverviewPage.test.tsx`

**Interfaces:**
- Consumes: tudo das Tasks 1 e 2; `usePolling`, `apiGet`, `UnauthorizedError`, `useAuth().authEpoch`, `SHELL_POLL_MS` (`shell/useShellData.ts`), `executionPath`.
- Produces: `OverviewPage` (sem props; a rota já existe) e `OverviewSkeleton()` com `role="status"` e `aria-label="Loading overview"`.

- [ ] **Step 1: Escrever os testes que falham** em `OverviewPage.test.tsx`

Helper: `fetchMock` por caminho (`/api/overview`, `/api/health`), como em `AppLayout.test.tsx`; render com `AuthProvider` + `MemoryRouter` e três rotas: `/` → `OverviewPage`, `/executions` e `/executions/:ref` → uma sonda que mostra `pathname + search`. Dados base: `needs_you` com `COM-89` (o `item` da Task 2, com `expires_soon: true`); `cards` = active 12/9, merges 18/14, cost 412.8/440; `active` com uma issue `ATL-157` "Bulk invite members from CSV", `running`; Temporal ok, webhook recente, workspace não novo.

| Teste | Dados | Deve valer |
|---|---|---|
| `shows the three sections` | base | `Needs you`, `View all 1 →` com href `/executions?state=waiting`; `12`, `↑ 3 vs last week`, `18`, `↑ 4 vs last week`, `$412.80`, `↓ 6% vs last week`; `1 issue`; `ATL-157`; `View all issues →` com href `/executions`; sem `Illustrative data` |
| `question near timeout is urgent` | base | `question-card` com `data-urgent="true"` |
| `hides Needs you when empty` | `needs_you: []` | sem heading `Needs you`; cards presentes |
| `no active issues` | `active: []` | `0 issues`, `No active issues` |
| `opens the execution from the table` | clicar na linha `ATL-157` | sonda `/executions/ATL-157` |
| `opens the execution from Answer` | clicar `Answer` | sonda `/executions/COM-89` |
| `loading` | `fetch` pendente | `role=status` "Loading overview"; `h1` `Overview` |
| `new workspace` | `workspace.new: true` | `Connect your first project`; link `Read setup guide` com o href fixo; sem cards |
| `no webhook, nothing to show` | `recent: false`, listas vazias | `No events from Linear`; link `Check webhook` com o href fixo; sem cards |
| `no webhook with work on screen` | `recent: false`, base | `role=alert` com `No events from Linear` **e** `ATL-157` |
| `Temporal unreachable` | `temporal: "unreachable"`, `temporal_available: false`, `active: []`, `active_issues` null/null, `answerable: false` | `role=alert` com título e descrição fixos; nota de Needs you da variante; `Answer` desabilitado; `Live state unavailable`; `Active issues unavailable`; `18` e `$412.80` continuam; sem `No events from Linear` mesmo com `recent: false` |
| `Retry reloads health and overview` | idem; API volta ao normal; clicar `Retry` | nova chamada aos dois caminhos; Alert some |
| `new workspace with Temporal down` | `new: true` + unreachable | Alert **e** `Connect your first project` |
| `API error on first load` | overview 500 | `Can't load the overview`; sem esqueleto |
| `keeps data when the API fails later` | carrega; depois 500 com timers falsos avançando `SHELL_POLL_MS` | `ATL-157` continua e aparece `Can't load the overview` |
| `health fails, overview works` | health 500 | `ATL-157`; sem esqueleto e sem Alert |
| `401 shows no error alert` | 401 em tudo | sem `Can't load the overview` e sem esqueleto |

- [ ] **Step 2: Ver falhar** — `npx vitest run src/pages/overview/OverviewPage.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implementar `OverviewPage`** com esta ordem de decisão:

```tsx
// depois do h1 "Overview" (visualmente oculto, position: absolute, para não gerar gap no .content)
const down = temporalDown(health.data, overview.data);
const aviso = webhookNotice(health.data, overview.data);
const falhou = overview.error != null && !(overview.error instanceof UnauthorizedError);
// 1. Alert danger "Can't load the overview", se falhou
// 2. Alert danger "Can't reach Temporal", se down
// 3. corpo:
//    health.data?.workspace.new                           → EmptyState do workspace novo
//    overview.data == null && overview.error               → nada (o Alert ou o AuthNotice já explica)
//    overview.data == null, ou health sem data e sem erro → OverviewSkeleton
//    aviso === "empty"                                    → EmptyState do webhook
//    senão → [Alert attention se aviso === "alert"], Needs you (se houver), cards, Active issues
```

  Com `overview.error` e sem dados, o corpo é vazio. Os dois `usePolling` usam `SHELL_POLL_MS` e `[authEpoch]`; `Retry` (Button small) chama os dois `reload`. Link dentro do Alert do webhook: `ExternalLinkButton size="small" arrow={false}`. `EmptyState` centralizado por um wrapper flex.

  Cards: `<div>` flex com gap 16 e três `KpiCard` `metric`, espalhando `countDelta`/`costDelta`. Custo por `formatCost`. Com `down`, o card de ativas é `value={null} detail="Live state unavailable"`.

  Active issues: `Panel` com `noteTone="muted"` e nota `1 issue`/`N issues` (ou `—` com `down`). Conteúdo: `IssueTable` com `onOpen` navegando para `executionPath(id)` e `empty={<EmptyState title="No active issues" description="Issues the factory picks up from Linear show up here." />}`; com `down`, o EmptyState fixo no lugar da tabela.

- [ ] **Step 4: Implementar `OverviewSkeleton`**: blocos com a forma das seções: painel de 160px, três cards de 112px lado a lado, painel de 320px; fundo `--color-bg-surface`, borda padrão, raio 10px, pulso de opacidade desligado com `prefers-reduced-motion`.
- [ ] **Step 5: Ajustar `App.test.tsx`**: o mock devolve o corpo do header para qualquer caminho, o que quebra a tela nova. Responder `/api/header` e `/api/health` como hoje e 404 para o resto. Os de `AppLayout.test.tsx` já dão 404 e devem passar sem mudança.
- [ ] **Step 6: Ver passar** — `npx vitest run src/pages/overview src/App.test.tsx src/shell`, PASS.
- [ ] **Step 7: Docs** — em `docs/architecture.md`, na linha de `pages/`, dizer que a Overview (PER-58) consulta `/api/overview` e `/api/health` a cada 30 s, porque `/api/overview` pode levar 20 s com o Temporal lento.
- [ ] **Step 8: Conferir no navegador** — `npm run dev -- --port 5158 --strictPort`, com `/api` respondido por mocks locais (interceptação no navegador, ou um servidor temporário no scratchpad; não commitar). Comparar com o Figma a 1440px: normal, workspace novo, sem webhook (vazio e Alert), Temporal fora, e a linha urgente com a barra âmbar. Encerrar só o Vite que você subiu.
- [ ] **Step 9: Fechamento** — `npm test`, `npm run build` e, na raiz do worktree, `PYTHONPATH=src python3 -m tests.parallel`. Expected: tudo passa; se a suíte Python não rodar por falta de venv, dizer isso no PR (nenhum arquivo Python muda).
- [ ] **Step 10: Commit** — `feat: tela Overview com dados reais e estados (PER-58)`
