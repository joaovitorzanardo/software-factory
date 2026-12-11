# PER-66 · AI providers (lista, ordem e failover) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar a página Settings › AI providers: os dois provedores com status e uso, troca de ordem, failover automático e desconexão.

**Architecture:** A tela fica toda em `frontend/src/pages/settings/` e consome `GET /api/providers`, `PUT /api/providers/config` e `DELETE /api/providers/{id}/credential`. O hook `useProviders` concentra polling, mudança otimista, rollback e fila de gravações; os componentes só desenham. No back, só o `connector` ganha o estado "failover indisponível".

**Tech Stack:** React 19 + TypeScript, CSS Modules, Vitest + Testing Library; Python 3.12, FastAPI, `unittest`. Nenhuma dependência nova.

**Spec:** https://linear.app/joao-vitor-zanardo/issue/PER-66 (épica PER-11). Não há spec em arquivo: as decisões estão abaixo. Figma: fileKey `eLOI66VDQzsrco0jfPR90Q`, frames `117:791` (overview), `145:3951` (failover off), `145:4085` (ordem trocada), `145:3940` (diálogo), `117:1317` (não conectado), `117:1573` (expirado), `117:910` (Manage aberto).

## Decisões tomadas

O usuário dispensou as perguntas. As marcadas com **[revisar]** divergem do Figma ou da issue.

1. **[revisar] Diálogo de desconexão usa o texto da API** (`disconnect_impact.text`). O "Tasks will move to Codex." do Figma é falso: o failover só cobre limite de uso (decisão da PER-78, `docs/architecture.md`). Com failover ligado, o primário mostra "Tasks that use Claude Code will stop until you connect it again. Failover only switches to Codex on usage limits."
2. **[revisar] O toast "Claude Code disconnected" não tem "Undo"** (o Figma mostra). A credencial é apagada e a API nunca a devolve: não há como desfazer.
3. **[revisar] Os botões de login aparecem desabilitados** até a PER-68 e a PER-69 ligarem o fluxo.
4. **[revisar] "Manage" já expande o card, só com o "Disconnect"** (e o aviso de credencial do ambiente). Sem isso não haveria de onde desconectar. A PER-67 preenche o resto.
5. **[revisar] Mudança pequena na API:** `connector` ganha `can_toggle` e o texto "Automatic failover is unavailable." / "Connect Codex to enable failover." (frame `117:1317`). O texto é derivado, e o CLAUDE.md proíbe regra de negócio no front.
6. **[revisar] Contraste:** o badge Primary/Fallback segue o Figma ao pé da letra (texto claro sobre `color/status/neutral`, cerca de 2:1). O toggle desligado usa o desenho do frame `117:1317`, porque o de `145:3988` quase some no fundo.
7. **Rota:** a tela fica em `/settings`, com a trilha "Factory / Settings / AI providers". "General" e "Integrations" são texto desabilitado.
8. **Sem fallback configurado** (padrão do banco: `fallback: null`): o outro provedor aparece embaixo, sem badge. Ligar o failover ou trocar a ordem grava o outro provedor como fallback.
9. **Linha "Task providers":** usa `tasks.text`. Cor por `tasks.state`: `primary` secundária, `failover`/`paused` âmbar, `stopped` vermelha. Em vez de "No provider connected. Tasks can't run." fica o texto da API ("Tasks are stopped: connect Claude Code to run them.").
10. **"Undo" desfaz só aquela mudança**, aplicada sobre a config atual: desfazer o failover não desfaz uma troca de ordem feita depois.
11. **`expired` e `test_failed`:** badges "Sign-in expired" (âmbar) e "Error" (vermelho), como nos frames da PER-67. Os avisos dentro do card são da PER-67.
12. **Toggle e abas ficam em `pages/settings/`**, não em `components/`: só esta tela usa.

## Global Constraints

- Textos da UI em inglês; comentários, docs e commits em português.
- Commits `<tipo>: <descrição> (PER-66)`, com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Hex só em `styles/tokens.css`; o resto usa `var(--…)`. Nenhum token novo é necessário.
- Nada fora de `pages/settings/` muda no front, exceto `shell/breadcrumb.ts` e os testes `shell/Header.test.tsx` e `shell/AppLayout.test.tsx`.
- Nenhum segredo na tela: só `mask`, `account_display` e `env_var` (nome). Não renderizar `account` nem `last_test.message`.
- Testes do front usam `TZ=UTC` (já em `vite.config.ts`).
- Vite, se preciso: porta 5166. Não usar a 8001 nem a 5173.
- Worktree `/home/joaov/projects/sf-wt/per-66`; `cd frontend && npm ci` antes da Task 2 (não há `node_modules`).

## Review Focus

1. Dois cliques rápidos (trocar a ordem e clicar em Undo com gravação em voo): as gravações saem em ordem e nenhuma some → Task 3, `serializes saves`.
2. Polling que responde durante uma gravação: a tela não volta ao valor antigo → Task 3, `keeps the optimistic change when a poll lands mid-save`.
3. Banco novo, com `fallback: null`: ligar o failover não pode dar 422 → Task 3, `turns failover on without a fallback`.
4. Provedor sem conta, plano, janela ou teste (recém-conectado ou API key): sem "null" nem "NaN" → Task 2, `omits what the API does not know`.
5. Sessão expirada (401) ao salvar: desfaz na tela, sem toast; o `AuthNotice` avisa → Task 3, `rolls back silently on 401`.

## Mapa de arquivos

| Arquivo | Papel |
|---|---|
| `src/software_factory/providers/task_summary.py`, `http_api.py` | `connector` com `can_toggle` |
| `frontend/src/pages/settings/types.ts` | tipos da resposta |
| `…/providerTexts.ts` | formatação pura das linhas do card |
| `…/ProviderCard.tsx` + `.module.css` | card e painel Manage |
| `…/Toggle.tsx`, `…/FailoverConnector.tsx` + `.module.css` | switch e conector |
| `…/useProviders.ts` | dados, gravação otimista, desconexão |
| `…/SettingsPage.tsx` + `.module.css` | página |
| `…/icons/claude.svg`, `codex.svg` | logos do Figma |

---

### Task 1: API diz quando o failover está indisponível

**Files:**
- Modify: `src/software_factory/providers/task_summary.py` (`connector`), `src/software_factory/providers/http_api.py:186-188` e `:330`
- Modify: `README.md:476`, `docs/architecture.md` (item "Resumo e impacto" da PER-74)
- Test: `tests/test_provider_task_summary.py`, `tests/test_providers_api.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class Connector: title: str; detail: str; can_toggle: bool` e `connector(config: ProviderConfig, usable: Callable[[str], bool]) -> Connector`. JSON: `connector: {title, detail, can_toggle}`.

Regra: `other` é o provedor de `PROVIDERS` diferente do primário. Se `usable(other)` é falso: título `"Automatic failover is unavailable."`, detalhe `f"Connect {provider_label(other)} to enable failover."`, `can_toggle = config.failover` (dá para desligar, não para ligar). Se é verdadeiro: textos de hoje e `can_toggle = True`.

- [ ] **Step 1: Testes.** Em `test_provider_task_summary.py`, trocar `test_connector` por:

```python
    def test_connector(self) -> None:
        def all_usable(p: str) -> bool:
            return True

        on = connector(CFG_ON, all_usable)
        self.assertEqual(on.title, "If Claude Code hits its usage limit → switch to Codex")
        self.assertNotIn("error", on.title + on.detail)
        self.assertEqual(connector(CFG_OFF, all_usable).title, "Automatic failover is off")
        self.assertEqual(connector(ProviderConfig("claude"), all_usable).title, "No fallback provider")
        self.assertTrue(on.can_toggle and connector(ProviderConfig("claude"), all_usable).can_toggle)

    def test_connector_unavailable_without_the_other_provider(self) -> None:
        for config, can_toggle in ((CFG_OFF, False), (ProviderConfig("claude"), False), (CFG_ON, True)):
            c = connector(config, lambda p: p == "claude")
            self.assertEqual(
                (c.title, c.detail, c.can_toggle),
                ("Automatic failover is unavailable.", "Connect Codex to enable failover.", can_toggle),
            )

    def test_connector_ignores_a_disconnected_primary(self) -> None:
        self.assertTrue(connector(CFG_OFF, lambda p: p == "codex").can_toggle)
```

Em `test_providers_api.py`, `test_listing_tasks_connector_and_disconnect_impact`: a linha 271 (nada conectado) passa a esperar `"Automatic failover is unavailable."`; depois de `self.set_secret(client)` acrescentar `self.set_secret(client, "codex", "sk-proj-codexcodexcodex1234")`, e após o GET seguinte:

```python
        self.assertEqual(
            body["connector"],
            {
                "title": "If Claude Code hits its usage limit → switch to Codex",
                "detail": "Switches to the fallback provider at the next session. Work done so far is kept.",
                "can_toggle": True,
            },
        )
```

- [ ] **Step 2:** `PYTHONPATH=src python3 -m unittest tests.test_provider_task_summary tests.test_providers_api` → FAIL.
- [ ] **Step 3: Implementar.** `_connector_json(config, usable)` devolve os três campos; `listing()` passa `registry.usable`.
- [ ] **Step 4:** Mesmo comando → PASS.
- [ ] **Step 5: Docs.** README: `connector` vira `{title, detail, can_toggle}`, com uma frase sobre quando é `false`. `architecture.md`: uma frase no item citado; deploy sem restrição.
- [ ] **Step 6: Commit** `feat: conector de failover indisponível na API de provedores (PER-66)`.

---

### Task 2: Tipos, textos e card do provedor

**Files:**
- Create em `frontend/src/pages/settings/`: `types.ts`, `providerTexts.ts`, `ProviderCard.tsx`, `ProviderCard.module.css`, `icons/claude.svg`, `icons/codex.svg`
- Test: `providerTexts.test.ts`, `ProviderCard.test.tsx`, `fixtures.ts` (mesma pasta)

**Interfaces:**
- Consumes: `Button` (`components/Button`), `Alert`.
- Produces:

```ts
// types.ts
export type ProviderId = "claude" | "codex";
export type ProviderConfig = { primary: ProviderId; fallback: ProviderId | null; failover: boolean };
export type Provider = {
  id: ProviderId;
  label: string;
  role: "primary" | "fallback" | null;
  status: "connected" | "disconnected" | "expired" | "test_failed";
  auth_method: "api_key" | "account" | null;
  mask: string | null;
  managed_by_env: boolean;
  env_var: string | null;
  account_display: string | null;
  plan_label: string | null;
  expires_at: string | null;
  renewal: "auto" | "expires" | null;
  window: { utilization: number; resets_at: string } | null;
  last_test: { tested_at: string } | null;
  error: string | null;
  disconnect_impact: { code: string; text: string } | null;
};
export type ProvidersResponse = {
  config: ProviderConfig;
  tasks: { state: "primary" | "failover" | "paused" | "stopped"; text: string; resumes_at: string | null };
  connector: { title: string; detail: string; can_toggle: boolean };
  providers: Provider[];
};

// providerTexts.ts
export function accountLine(p: Provider): string | null;
export function usageLine(p: Provider): string;
export function usagePercent(p: Provider): number | null; // 0..100 inteiro
export function testLine(p: Provider, now: Date): string;

// ProviderCard.tsx
export function ProviderCard(props: { provider: Provider; now: Date; onDisconnect: (p: Provider) => void }): JSX.Element;

// fixtures.ts (só testes)
export function provider(id: ProviderId, partial?: Partial<Provider>): Provider; // conectado, com todos os campos
export function providersResponse(partial?: Partial<ProvidersResponse>): ProvidersResponse; // claude primário, codex fallback, failover on
```

Textos:

| Função | Regra |
|---|---|
| `accountLine` | com `account_display`: `Signed in as {account_display}` + ` · {plan_label}` se houver; senão, `api_key` com `mask`: `API key {mask}`; senão `null` |
| `usageLine` | `5-hour usage 62% · resets 14:30` (hora local, `Intl` `en-GB`, 2 dígitos); sem `window`: `Usage unavailable` |
| `testLine`, 1ª parte | `Last tested just now` (<60 s), `N min ago` (<60 min), `N h ago` (<24 h), `N d ago`; sem teste: `Not tested yet` |
| `testLine`, 2ª parte (` · `) | `status === "expired"`: `Sign-in expired`; `renewal === "auto"`: `Refreshes automatically`; `renewal === "expires"` com `expires_at`: `Sign-in expires Nov 2027` (`en-US`, mês curto); senão nada |

- [ ] **Step 1: Baixar os logos** (URLs temporárias do Figma, valem até cerca de 2026-12-18; se expirarem, `get_design_context` do nó `117:791` e pegar `imgClaudeCodeMark` e `imgCodexMark`):

```bash
mkdir -p frontend/src/pages/settings/icons && cd frontend/src/pages/settings/icons
A=https://www.figma.com/api/mcp/asset/e54aa1aa-2c0b-41d0-9087-1610ce2dee76
curl -fL -o claude.svg $A/adbacc8303ca4256.svg && curl -fL -o codex.svg $A/481fa2f6ee0c7e00.svg
wc -c *.svg   # 2693 e 4211
```

Usar em `<img alt="" width={24} height={24}>`, sem editar o SVG.

- [ ] **Step 2: Testes de `providerTexts`**, com `now = 2026-12-11T12:00:00Z`:

```ts
it("formats a connected subscription", () => {
  const p = provider("claude", {
    account_display: "j•••@gmail.com", plan_label: "Max plan",
    window: { utilization: 0.62, resets_at: "2026-12-11T14:30:00Z" },
    last_test: { tested_at: "2026-12-11T11:58:00Z" }, renewal: "expires", expires_at: "2027-11-20T00:00:00Z",
  });
  expect(accountLine(p)).toBe("Signed in as j•••@gmail.com · Max plan");
  expect(usageLine(p)).toBe("5-hour usage 62% · resets 14:30");
  expect(usagePercent(p)).toBe(62);
  expect(testLine(p, now)).toBe("Last tested 2 min ago · Sign-in expires Nov 2027");
});
it("omits what the API does not know", () => {
  const p = provider("claude", { account_display: null, plan_label: null, auth_method: "account", window: null, last_test: null, renewal: null, expires_at: null });
  expect(accountLine(p)).toBeNull();
  expect(usageLine(p)).toBe("Usage unavailable");
  expect(usagePercent(p)).toBeNull();
  expect(testLine(p, now)).toBe("Not tested yet");
});
it("shows only the mask of an API key", () => {
  expect(accountLine(provider("claude", { account_display: null, auth_method: "api_key", mask: "••••1234" }))).toBe("API key ••••1234");
});
it.each([
  ["2026-12-11T11:59:30Z", "Last tested just now"],
  ["2026-12-11T12:00:30Z", "Last tested just now"], // relógio do servidor adiantado
  ["2026-12-11T09:00:00Z", "Last tested 3 h ago"],
  ["2026-12-09T12:00:00Z", "Last tested 2 d ago"],
])("last tested %s", (tested_at, texto) => {
  expect(testLine(provider("claude", { last_test: { tested_at }, renewal: null }), now)).toBe(texto);
});
it("codex refreshes; expired wins over renewal", () => {
  expect(testLine(provider("codex", { last_test: null, renewal: "auto" }), now)).toBe("Not tested yet · Refreshes automatically");
  expect(testLine(provider("codex", { last_test: null, renewal: "auto", status: "expired" }), now)).toBe("Not tested yet · Sign-in expired");
});
it("clamps the usage", () => {
  expect(usagePercent(provider("claude", { window: { utilization: 1.2, resets_at: "2026-12-11T14:30:00Z" } }))).toBe(100);
});
```

- [ ] **Step 3: Testes de `ProviderCard`:**

| Teste | Afirma |
|---|---|
| `connected card` | heading 3 "Claude Code"; textos "Primary" e "Connected"; `role="meter"` de nome "Claude Code 5-hour usage" com `aria-valuenow="62"`; sem botão "Sign in with Claude" |
| `no badge without a role` | `role: null` → nem "Primary" nem "Fallback" |
| `not connected` (claude e codex) | "Not connected"; `Connect your account to use {label} for tasks.`; botão "Sign in with Claude"/"Sign in with ChatGPT" desabilitado; sem "Manage", sem medidor |
| `unreadable credential` | `disconnected` com `error: "FACTORY… texto do back"` → "The saved credential can't be read. Check FACTORY_CREDENTIALS_KEY on the server."; o texto do back não aparece |
| `expired` / `test_failed` | "Sign-in expired" / "Error", com "Manage" |
| `manage toggles the panel` | `Manage` com `aria-expanded="false"` → clique → `"true"` e botão "Disconnect"; clique nele chama `onDisconnect(provider)`; segundo clique em Manage esconde |
| `env credential` | `managed_by_env`, `env_var: "CLAUDE_CODE_OAUTH_TOKEN"` → painel com "Set by environment variable CLAUDE_CODE_OAUTH_TOKEN. Remove it from .env to manage it here." e "Disconnect" desabilitado |
| `no meter without a window` | `window: null` → "Usage unavailable", sem `role="meter"` |

- [ ] **Step 4:** `cd frontend && npx vitest run src/pages/settings` → FAIL.
- [ ] **Step 5: Implementar.** O card é `<section aria-label={label}>`. Medidas (Figma `117:863`):
  - Card: fundo `--color-bg-surface`, borda 1px `--color-border-default`, raio `--radius-md`; altura interna 164 (conectado) ou 154 (não conectado).
  - Logo: caixa 40×40 em (24, 24), fundo `--color-bg-control`, raio `--radius-md`, ícone 24. Coluna de texto em x=80.
  - Nome: 600 16px/23px, y=20. Badge do papel: gap 16, altura 24, padding 0 11px, raio `--radius-sm`, fundo `--color-status-neutral`, texto `--color-text-primary` UI/12 Medium. Badge de status: gap 20, padding 4/10, raio `--radius-sm`, bolinha 5px, gap 6.
  - Cores do status (fundo/texto): `connected` `success-bg`/`success`; `disconnected` `brand-selected`/`text-secondary`; `expired` `attention-bg`/`attention`; `test_failed` `danger-bg`/`danger`.
  - Linhas UI/12 Regular `--color-text-secondary`: conta y=49, uso y=80, teste y=126. Barra y=106: 240×4, raio 2px, trilho `--color-border-divider`, preenchimento `--color-status-running`. Não conectado: frase y=66, botão Primary y=100.
  - "Manage": `Button` secondary em y=22, a 24px da borda direita; aberto mostra `Manage ^` (`^` com `aria-hidden`).
  - Painel: divisor 1px `--color-border-divider` com 24px de recuo, padding 20px 24px 24px, "Disconnect" `danger` à direita; o aviso do ambiente é `Alert tone="info"`.
  - Em fluxo normal (flex e margens), sem `position: absolute`; linha nula some sem deixar buraco.
- [ ] **Step 6:** Mesmo comando → PASS. Commit `feat: card de provedor (PER-66)`.

---

### Task 3: Hook `useProviders`

**Files:**
- Create: `frontend/src/pages/settings/useProviders.ts`
- Test: `frontend/src/pages/settings/useProviders.test.tsx`

**Interfaces:**
- Consumes: `apiGet`, `apiSend`, `ApiError`, `UnauthorizedError` (`api/client`); `usePolling`; `useAuth().authEpoch`; `useToast`; tipos e fixtures da Task 2.
- Produces:

```ts
export const PROVIDERS_POLL_MS = 30_000;
export function useProviders(): {
  data: ProvidersResponse | null;  // com a mudança otimista aplicada
  error: unknown;                  // erro de carga (o último data é mantido)
  reload: () => void;
  saving: boolean;
  swapOrder: () => void;
  setFailover: (on: boolean) => void;
  disconnect: (p: Provider) => Promise<void>; // nunca rejeita; resolve quando terminou
};
```

Comportamento:

- **Mudança** = `(c: ProviderConfig) => ProviderConfig`, aplicada sobre a config mais recente **quando a vez dela chega** numa fila de promises (um ref). A config mais recente é um ref atualizado por cada GET (fora de gravação) e cada resposta de PUT.
- **Ao gravar:** mostra a config nova na hora (só `config` e `providers[].role`; os textos esperam o PUT). Sucesso: mostra a resposta do PUT, chama `reload()` e larga a cópia local quando chega um `data` novo. Falha: descarta a cópia local.
- **Polling durante a gravação** não derruba a cópia local.
- **`swapOrder`:** `primary` = o outro, `fallback` = o primário atual, `failover` mantido. Toast `Fallback order changed`.
- **`setFailover(on)`:** `fallback: c.fallback ?? outro`, `failover: on`. Toast `Failover turned on`/`Failover turned off`.
- **Undo** (`prev` = config de antes; sem toast no sucesso):

```ts
// troca de ordem: volta a ordem, mantém o failover atual se ainda couber
const desfazerOrdem = (prev) => (c) => ({ primary: prev.primary, fallback: prev.fallback, failover: prev.fallback !== null && c.failover });
// failover: volta o failover; o fallback só volta se a ordem não mudou no meio
const desfazerFailover = (prev) => (c) => ({ ...c, failover: prev.failover, fallback: c.primary === prev.primary ? prev.fallback : c.fallback });
```

- **Falha de PUT:** toast `error` `Couldn't save changes` com `Retry`, que repete a mesma mudança. `UnauthorizedError`: sem toast.
- **`disconnect`:** `DELETE /api/providers/{id}/credential`. Sucesso: toast `saved` `{label} disconnected`, sem ação, e `reload()`. Falha: toast `error` `Couldn't disconnect {label}` com `Retry`; em 409 (`env_managed`), sem `Retry`; em 401, sem toast.

- [ ] **Step 1: Testes** com `fetch` mockado (padrão de `AppLayout.test.tsx`), `renderHook` dentro de `AuthProvider` + `ToastProvider`; o mock responde ao PUT aplicando o corpo à fixture:

| Teste | Afirma |
|---|---|
| `swaps and undoes` | `swapOrder()` → PUT com `{"primary":"codex","fallback":"claude","failover":true}` e header `X-Factory-UI: 1`; toast "Fallback order changed"; Undo → PUT com a config original; toast sumiu e não surge outro |
| `turns failover off and undoes` | toast "Failover turned off"; Undo → PUT com `failover: true` |
| `turns failover on without a fallback` | config `{claude, null, false}` → PUT `{"primary":"claude","fallback":"codex","failover":true}` |
| `swaps without a fallback` | config `{claude, null, false}` → PUT `{"primary":"codex","fallback":"claude","failover":false}` |
| `undo of failover keeps a later swap` | failover off, depois swap, depois Undo do primeiro toast → último PUT `{"primary":"codex","fallback":"claude","failover":true}` |
| `is optimistic` | PUT pendente → `data.config.primary === "codex"`, papéis trocados, `saving === true` |
| `rolls back with Retry` | PUT 500 → `data.config` original; toast "Couldn't save changes"; Retry → novo PUT igual; com 200 surge "Fallback order changed" |
| `rolls back silently on 401` | PUT 401 → config original; nenhum toast |
| `serializes saves` | duas mudanças com o 1º PUT pendente → só 1 PUT; resolvido, sai o 2º, calculado sobre a resposta do 1º |
| `keeps the optimistic change when a poll lands mid-save` | PUT pendente + GET antigo (`reload()`) → `data.config.primary` segue "codex" |
| `disconnects` | DELETE em `/api/providers/claude/credential`; toast "Claude Code disconnected" sem botão; novo GET |
| `disconnect failure` | 500 → "Couldn't disconnect Claude Code" com Retry; 409 → sem Retry; 401 → nenhum toast |

- [ ] **Step 2:** `cd frontend && npx vitest run src/pages/settings/useProviders.test.tsx` → FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4:** Mesmo comando → PASS. Commit `feat: dados e gravação dos provedores no front (PER-66)`.

---

### Task 4: Conector, página e docs

**Files:**
- Create em `frontend/src/pages/settings/`: `Toggle.tsx`, `FailoverConnector.tsx`, `FailoverConnector.module.css`, `SettingsPage.module.css`
- Modify: `frontend/src/pages/settings/SettingsPage.tsx`, `frontend/src/shell/breadcrumb.ts`, `docs/architecture.md`
- Test: `FailoverConnector.test.tsx`, `SettingsPage.test.tsx`; ajustes em `shell/Header.test.tsx` e `shell/AppLayout.test.tsx`

**Interfaces:**
- Consumes: `ProviderCard` (Task 2), `useProviders` (Task 3), `ConfirmDialog`, `Alert`, `Button`.
- Produces:

```ts
export function Toggle(props: { checked: boolean; disabled?: boolean; label: string; onChange: (on: boolean) => void }): JSX.Element;
export function FailoverConnector(props: {
  connector: ProvidersResponse["connector"]; failover: boolean; busy: boolean;
  onSwap: () => void; onToggle: (on: boolean) => void;
}): JSX.Element;
```

- [ ] **Step 1: Testes de `FailoverConnector`:**

| Teste | Afirma |
|---|---|
| `shows the connector` | `title` e `detail` da API; `role="switch"` de nome "Automatic failover" com `aria-checked="true"`; texto "On" |
| `acts` | "Swap order" chama `onSwap`; o switch chama `onToggle(false)`, por clique e por Espaço |
| `unavailable` | `can_toggle: false`, failover off → switch desabilitado, "Off"; "Swap order" habilitado |
| `busy` | os dois desabilitados |

- [ ] **Step 2: Testes de `SettingsPage`** (`fetch` mockado, dentro de `AuthProvider` + `ToastProvider`):

| Teste | Afirma |
|---|---|
| `heading and tabs` | h1 "AI providers"; "Choose the providers that run your tasks and manage their connections."; "AI providers" com `aria-current="page"`; "General" e "Integrations" com `aria-disabled="true"` |
| `primary first` | config com Codex primário → a primeira `section` é Codex, mesmo a API listando Claude antes |
| `task line` | `tasks.text` na tela; `data-state` = `tasks.state` |
| `paused shows when it resumes` | `paused`, `resumes_at` hoje às 14:30 → "Resumes 14:30."; em outro dia → "Resumes Dec 13, 14:30." |
| `primary not connected` | "Primary provider isn't connected." entre o primeiro card e o conector; some quando conectado |
| `loading` | GET pendente → `role="status"` "Loading providers…" |
| `load error` | GET 500 → alerta "Couldn't load providers"; "Try again" recarrega |
| `401 leaves it to the AuthNotice` | GET 401 → sem "Couldn't load providers" |
| `keeps data when a poll fails` | GET ok e depois 500 → os cards continuam, sem alerta |
| `disconnect asks first` | Manage → Disconnect → diálogo "Disconnect provider" com o `disconnect_impact.text`; nenhum DELETE; Cancel fecha sem DELETE |
| `disconnect confirms` | confirmar → DELETE pendente com os botões do diálogo desabilitados; ao terminar (ok ou erro), o diálogo fecha |
| `never shows secrets` | resposta com `account: "joao@gmail.com"` e `last_test.message: "segredo"` a mais → nenhum dos dois no `document.body` |

- [ ] **Step 3: Ajustar a casca.** `Header.test.tsx`: `/settings` → `["Factory", "Settings", "AI providers"]` (também com `/` no fim). `AppLayout.test.tsx`: `/settings` → "AI providers", e `renderEm` ganha `ToastProvider` em volta do `MemoryRouter` (a página usa `useToast`).
- [ ] **Step 4:** `cd frontend && npx vitest run src/pages/settings src/shell` → FAIL.
- [ ] **Step 5: Implementar.** Medidas (Figma `117:850` a `117:879`):
  - Cabeçalho: padding 10px 0 18px; h1 UI/24 Semi Bold; descrição 14px abaixo, UI/13 Regular secundária.
  - Abas: `<nav aria-label="Settings">` de 37px, borda inferior 1px `--color-border-divider`, gap 44px, UI/13 Medium secundária; a ativa com peso 600, `--color-text-primary` e sublinhado de 2px `--color-brand-selected`.
  - Conteúdo: 9px extras acima (somados ao gap 20 do `.content`), coluna com gap 16. h2 "Task providers" 600 16px/23px em 24px; linha de status UI/12 Medium em 30px.
  - Aviso "Primary provider isn't connected.": UI/12 Medium, `--color-status-attention`.
  - Conector, 80px: linha 1px `--color-line-connector` em x=43 (22px no topo e 22px embaixo), `↓` 20px secundária no meio; `⇅  Swap order` (`Button` secondary, dois espaços com `white-space: pre`) em x=64, y=23; textos em x=212 (título UI/13 Medium, y=11; detalhe UI/12 Regular secundária, y=41); à direita, com 24px de padding: "Automatic failover" UI/12 Medium, toggle, "On"/"Off" UI/12 Regular (gap 10).
  - Toggle: `<button role="switch">` 36×20, raio total, bolinha 16px. Ligado: trilho `--color-brand-selected`, bolinha `--color-bg-canvas` à direita. Desligado: trilho `--color-border-divider`, bolinha `--color-text-secondary` à esquerda. Desabilitado: `opacity: 0.4`. Foco: `--color-focus-ring`, como no `Button`.
  - O diálogo guarda `{ id, label, texto }` ao abrir e usa `confirmLabel="Disconnect"`, `tone="danger"`.
  - `now` = `new Date()` a cada render; o polling de 30 s atualiza.
- [ ] **Step 6:** Mesmo comando → PASS.
- [ ] **Step 7: Docs.** `docs/architecture.md`, em `pages/`: a tela `settings` é AI providers (PER-66), com `useProviders` fazendo gravação otimista em fila.
- [ ] **Step 8: Suítes completas.** `cd frontend && npm test && npm run build` → tudo verde, sem erro de tipo. `PYTHONPATH=src python3 -m tests.parallel` → OK.
- [ ] **Step 9: Conferir no navegador.** `npx vite --port 5166 --strictPort`, com `/api/*` mockado no navegador (Playwright em `~/.cache/ms-playwright`) ou um uvicorn em porta própria; viewport 1440×1164. Comparar com `117:791`, `145:3951`, `145:4085`, `145:3940` e `117:1317`. Encerrar só os processos que abriu.
- [ ] **Step 10: Commit** `feat: tela AI providers com ordem e failover (PER-66)`.

## Cobertura dos critérios de aceite

| Critério | Task |
|---|---|
| Cards com status, conta, uso e teste reais | 2, 4 |
| Swap e toggle salvam na hora, com Undo | 3, 4 |
| Desconectar sempre confirma, com o texto certo | 4 (texto da API, decisão 1) |
| Não conectado mostra aviso e botão de login | 2 (decisão 3) |
| Nenhum segredo na tela | 2, 4 (`never shows secrets`) |
