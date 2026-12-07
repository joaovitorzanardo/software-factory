# PER-31: stack do front e pendências do mock — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Registrar a stack do front (SPA React + Vite, polling, gráficos CSS/SVG), corrigir os frames pendentes do mock no Figma e abrir as issues de backend que o mock pede.

**Architecture:** Esta task não toca `src/`. Ela entrega três coisas: documentação no repo (`AGENTS.md`/`CLAUDE.md` e `docs/architecture.md`), edições no arquivo Figma "Software Factory" pelo MCP do Figma e três issues novas no Linear. O spec traz as decisões. O plano diz onde cada uma entra.

**Tech Stack:** Markdown, Figma MCP (`use_figma`, `get_screenshot`), Linear MCP (`save_issue`, `save_comment`).

**Spec:** `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md`

## Global Constraints

- Worktree: `/home/joaov/projects/software-factory-per31`, branch `feat/per-31-stack-do-front`. Trabalhe só aqui.
- `CLAUDE.md` é symlink para `AGENTS.md`: edite `AGENTS.md`.
- Docs, issues e comentários em português. Os textos de UI no Figma ficam em inglês, como o resto do mock.
- Commits: `docs: <descrição> (PER-31)`, com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Figma: arquivo `eLOI66VDQzsrco0jfPR90Q`, página "Fluxos" (`117:270`). Antes de qualquer `use_figma`, carregue a skill `/figma-use` e chame `create_session` com esse fileKey. Reuse o `sessionId` em todas as tasks de Figma.
- Figma: use instâncias do DS (`Toast`, `Alert`, stepper de pipeline). Não crie frames soltos. Variação nova vira variante. A paleta tem uma função por cor: azul = rodando, âmbar = precisa de você, vermelho = falhou, verde = sucesso/marca. Etapas não levam cor de status.
- Figma: antes de mexer num frame, duplique o original para a seção "Archive" (crie se não existir) com o sufixo " (old)".
- Fora do escopo: scaffolding do front (`package.json`, Vite, Dockerfile), qualquer mudança em `src/`, Export, seletor de workspace.
- Textos fixos (copiar exatamente):
  - Diálogo Stop: `Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume.`
  - Bloco Stopped: `Paused. Move the issue back to To Do to resume.`
  - Failed, por etapa: Planning → `Move the issue back to To Do to retry.`; Implementation → `Move the issue back to In Progress to retry.`; Review → `Move the issue back to In Review to retry.`
  - Card 5h com API key: título `API key`, valor `$<custo da sessão>`, legenda `No 5-hour window (paid per token)`.
  - Link Temporal: `Open in Temporal`.

## Review Focus

- O Failed sem etapa conhecida (falha antes de a etapa ser gravada): o mock precisa de um texto neutro. Use `Check the run in Temporal before retrying.` na variante "unknown stage" (Task 5).
- Card 5h quando a sessão é Codex com assinatura: continua com a janela, não com o custo. A variante API key é só para sessões sem janela (Task 6, anotação no frame).
- "View diff" com PR fechada sem merge: continua indo para `<pr_url>/files` (Task 6, anotação).
- Overview com Temporal fora: os cards que dependem do Temporal (issues ativas) mostram `—`, e os que vêm do SQLite (custo, merges) continuam com valor (Task 3).
- Project detail com issue na fila (sem tentativa): o stepper mostra só "Queued", sem "attempt" (Task 4).

---

### Task 1: Registrar a stack no repo

**Files:**
- Modify: `AGENTS.md` (nova seção `## Stack definida`, logo depois de `## External References`)
- Modify: `docs/architecture.md` (seção `## Stack`, novo bullet `**Front (PER-31):**` no fim da lista)
- Já criado: `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md`

**Interfaces:**
- Produces: a seção `## Stack definida`, que a PER-55 vai seguir.

- [ ] **Step 1: Adicionar a seção em `AGENTS.md`** com este conteúdo:

```markdown
## Stack definida
- Front: SPA React + Vite (TypeScript). O `vite build` gera estáticos servidos pelo FastAPI (`StaticFiles` + fallback para `index.html`) no app privado, nunca no túnel público; em dev o Vite faz proxy de `/api` para o uvicorn.
- O front só fala com `/api/*`; nada de SQLite, Temporal ou Linear direto do browser.
- Ao vivo: polling. Log pelo cursor de `GET /api/sessions/{key}/log?cursor=` (`next_cursor`, `done`); listas e detalhe recarregam em intervalo fixo enquanto houver issue rodando. Sem SSE/WebSocket.
- Gráficos: componentes próprios em CSS/SVG (barra horizontal, barra empilhada, sparkline) com a paleta do DS; sem biblioteca de gráficos.
- Textos derivados (Usage, dica de retomada do Failed) vêm prontos da API; o front não monta regra de negócio.
- Decisões e pendências do mock: `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md`.
```

- [ ] **Step 2: Adicionar o bullet em `docs/architecture.md` › `## Stack`:**

```markdown
- **Front (PER-31):** SPA React + Vite servido como estático pelo FastAPI no app privado; consome só `/api/*`, com polling (cursor no log) e gráficos em CSS/SVG. Detalhes em `AGENTS.md` › Stack definida.
```

- [ ] **Step 3: Verificar**

Run: `grep -n "## Stack definida" CLAUDE.md && grep -n "Front (PER-31)" docs/architecture.md`
Expected: uma linha de cada.

- [ ] **Step 4: Rodar a suíte (sanidade, só docs mudaram)**

Run: `PYTHONPATH=src python3 -m tests.parallel`
Expected: tudo OK (nenhum teste depende desses arquivos).

- [ ] **Step 5: Commit**

```bash
git add AGENTS.md docs/architecture.md docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md docs/superpowers/plans/2026-12-07-per-31-stack-do-front.md
git commit -m "docs: define a stack do front e registra as decisões do mock (PER-31)"
```

---

### Task 2: Abrir as issues de backend no Linear

**Files:**
- Modify: `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` (seção "Issues de backend a abrir": trocar cada item pelo identificador criado)

**Interfaces:**
- Produces: três identificadores `PER-<n>`, citados nas anotações do Figma (Tasks 5 e 6).

- [ ] **Step 1: Checar duplicatas.** `list_issues` no time "Personal" com `query` "texto por regra", "retomada Failed" e "assinatura ou API key". Se já existir uma issue equivalente, reaproveite-a.

- [ ] **Step 2: Criar as três issues** com `save_issue` (team "Personal", project "Software Factory", parent `PER-24`, label "Improvement", status Backlog). Cada descrição em português, curta, com "O que muda", "Critérios de aceite" e um bloco `>>> Agent notes` com os arquivos prováveis:
  1. **"Textos por regra da Usage (what drove the cost, resumo e notas)"**: `/api/usage` devolve `summary` e `notes` por painel, e `/api/usage/issues` devolve `drivers` por issue, montados por regra (tentativas, rodadas de fix, perguntas, conflito, % por etapa, share de cache). Arquivos: `ui/usage.py`, `ui/usage_http.py`, `tests/test_ui_usage*.py`. `relatedTo`: PER-65.
  2. **"Dica de retomada quando a issue falha"**: a execução expandida e o detalhe trazem `retry_hint` com o status do Linear conforme a etapa (Planejamento → To Do, Implementação → In Progress, Review → In Review, sem etapa → null). Arquivos: `ui/assemble.py`, `ui/http_api.py`. `relatedTo`: PER-59, PER-60, PER-27.
  3. **"Gravar se a sessão rodou por assinatura ou API key"**: coluna `auth_kind` (`subscription`/`api_key`) em `sessions`, gravada em `_run_session` a partir da credencial do provedor e exposta no detalhe da sessão, para o card 5h. Arquivos: `token_store.py`, `orchestration/activities.py`, `ui/reads.py`. Mudança de schema com migration idempotente. `relatedTo`: PER-60.

- [ ] **Step 3: Verificar** com `get_issue` em cada uma: parent `PER-24` e relações corretas.

- [ ] **Step 4: Atualizar o spec** com os três identificadores e fazer commit:

```bash
git add docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md
git commit -m "docs: liga as issues de backend do mock ao spec (PER-31)"
```

---

### Task 3: Figma — Projects v3 e Overview com Temporal fora

**Frames:** Projects `117:562`; Overview v3 `172:4147` (referência); Temporal unreachable `144:3954`.

**Interfaces:**
- Consumes: sessão do Figma (Global Constraints).

- [ ] **Step 1: Screenshot antes** (`get_screenshot`) de `117:562`, `172:4147` e `144:3954`. Arquive `117:562` e `144:3954`.
- [ ] **Step 2: Projects.** Remover os botões "Export projects" e "Sample data". Em cada card, preencher "7-day cost" com um valor em US$ e uma sparkline de 7 pontos (rampa verde do DS). Manter os cards (cerca de 5 projetos, sem tabela).
- [ ] **Step 3: Temporal unreachable.** Recriar a partir de uma cópia do Overview v3 (`172:4147`): cards da semana da v3, sem filtros, sem gráfico diário, sem os cards antigos "Needs you"/"Claude window". No topo, uma instância de `Alert` (vermelho, falha) com `Temporal is unreachable. Live state is unavailable; costs and history still load from the database.` Card de issues ativas com `—`. Custo e merges com valor (Review Focus). A tabela de issues ativas vira estado vazio com o mesmo motivo. Mantenha o nome e a posição do frame `144:3954` (substitua o conteúdo ou troque o frame e renomeie igual).
- [ ] **Step 4: Screenshot depois** dos dois frames. Confira: nenhum "Export"/"Sample data", sparkline presente, nenhum gráfico diário nem filtro no estado Temporal fora.

---

### Task 4: Figma — stepper do Project detail

**Frames:** Project detail `117:5149` (tabela "Recent issues"); referência do stepper: Executions v3 `197:4839`.

- [ ] **Step 1: Screenshot antes** e arquivar `117:5149`.
- [ ] **Step 2: Trocar o stepper** de cada linha de "Recent issues" por instâncias do componente de stepper usado em `197:4839` (três etapas + Done).
- [ ] **Step 3: Variar os estados** das linhas (no mínimo: Running · Implementation · attempt 2/5; Needs you · Review; Merged; Failed · Planning; Queued sem "attempt", conforme a Review Focus). Nenhum texto repetido em todas as linhas.
- [ ] **Step 4: Screenshot depois.** Confira se o stepper é instância do mesmo componente das Executions e se os estados variam.

---

### Task 5: Figma — textos de Stop, Stopped e Failed

**Frames:** linha expandida das Executions `214:5120`; detalhe `117:4199` e variantes `117:4519`, `117:4841`, `141:*` (inclui `141:4001`, log pausado). Use `get_metadata` na página para listar onde aparecem o diálogo Stop, o bloco Stopped e o bloco Failed.

**Interfaces:**
- Consumes: identificador da issue "Dica de retomada" (Task 2).

- [ ] **Step 1: Inventário.** Liste os nós com textos que contenham "moves the issue out of In Progress", "no PR is opened", "Move it back to In Progress" e "back to In Progress to retry". Arquive os frames afetados.
- [ ] **Step 2: Stop e Stopped.** Trocar pelos textos fixos de Global Constraints. O botão do diálogo continua "Stop".
- [ ] **Step 3: Failed por etapa.** Transformar o bloco Failed em componente com a propriedade `Stage = Planning | Implementation | Review | Unknown` e os textos fixos (Unknown → `Check the run in Temporal before retrying.`). Substituir as ocorrências por instâncias com a etapa coerente com o frame. Anotação ao lado: `Retry hint comes from the API (<identificador da Task 2>)`.
- [ ] **Step 4: Verificar.** Repita a busca do Step 1. Nenhuma ocorrência dos textos antigos. Faça screenshot de `214:5120` e `117:4199`.

---

### Task 6: Figma — detalhe da execução (card 5h, Temporal, View diff) e anotações da Usage

**Frames:** detalhe `117:4199` (e variantes onde o card ou o "View diff" aparecem); Usage v4 `237:5303`.

**Interfaces:**
- Consumes: identificadores das issues "Textos por regra" e "auth_kind" (Task 2).

- [ ] **Step 1: Card 5h.** Transformar o card em componente com a propriedade `Auth = Subscription | API key`. A variante API key leva os textos fixos de Global Constraints (sem barra de janela). Em uma variante do detalhe, usar `API key`. Anotação: `Subscription (Claude or Codex) shows the window; API key shows session cost (<id auth_kind>)`.
- [ ] **Step 2: Link Temporal.** Adicionar `Open in Temporal` discreto (texto secundário com ícone de link externo) no cabeçalho do detalhe, no menu "⋯" ou à direita dos links existentes. Anotação: `links.temporal from the API`.
- [ ] **Step 3: View diff.** Anotação junto do botão: `PR open/closed → <pr_url>/files; no PR → links.compare`.
- [ ] **Step 4: Usage.** Ao lado da frase-resumo, das notas dos dois painéis e da coluna "What drove the cost", anotação `Rule-based text from the API (<id textos por regra>)`. Os textos continuam.
- [ ] **Step 5: Screenshot depois** de `117:4199` e `237:5303`. Confira as variantes e as anotações.

---

### Task 7: Fechamento

- [ ] **Step 1: Comentário na PER-31** (`save_comment`, em português): a stack escolhida (link para a seção do `AGENTS.md`), a lista de pendências do mock com o que foi feito em cada uma e os três identificadores das issues novas.
- [ ] **Step 2: Rodar a suíte completa**

Run: `PYTHONPATH=src python3 -m tests.parallel`
Expected: OK.

- [ ] **Step 3: `git status` limpo e `git log` com os commits das Tasks 1 e 2.** A PR é aberta depois, no fluxo do `/implementar-plano`.
