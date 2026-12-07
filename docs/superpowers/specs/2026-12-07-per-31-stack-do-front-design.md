# PER-31: stack do front e pendências do mock (design)

Issue: [PER-31](https://linear.app/joao-vitor-zanardo/issue/PER-31/definir-a-stack-do-front-e-fechar-as-pendencias-do-mock) · épica PER-24 · bloqueia PER-55 (casca do app) e as demais issues de GUI (PER-57 a PER-65).

## Intenção

As issues de GUI só podem começar com a stack decidida e o mock fechado. Esta task registra a stack
no `CLAUDE.md`, corrige os frames do Figma que ainda não batem com o modelo real e abre issues de
backend para o que o mock pede e a API ainda não entrega. Ela não escreve código de front nem de backend.

## Objetivos

- Seção "Stack definida" no `CLAUDE.md` (= `AGENTS.md`, symlink) e linha do front em `docs/architecture.md` › Stack.
- Frames do Figma (página "Fluxos", `117:270`) coerentes com a pausa (PER-36), os estados da PER-27 e as decisões abaixo.
- Issues de backend no Linear para o que falta na API, ligadas às issues de GUI que precisam delas.

## Fora do escopo

- Scaffolding do front (`package.json`, Vite, Dockerfile): fica para a PER-55.
- Mudanças em `src/`, schema ou contrato da API.
- Export de projetos, seletor de workspace, Help e Account (fora da épica).

## Abordagens consideradas (stack)

| Opção | Prós | Contras | Escolha |
|---|---|---|---|
| **SPA React + Vite**, build estático servido pelo FastAPI | Consome direto o JSON que já existe em `/api/*` (PER-29). Lida bem com log ao vivo, filtros, paginação, linhas que expandem e diálogos | Node no build (estágio extra no Dockerfile) | **Escolhida** |
| HTMX + Jinja no FastAPI | Sem build de JS, tudo em Python | Repete em templates a montagem que a API JSON já faz. Diálogos, log ao vivo e filtros dão mais trabalho | Não |
| SPA sem framework (TS puro ou Preact) | Bundle menor | Gestão de estado das telas fica por nossa conta | Não |

## Decisões (do usuário, 2026-12-07)

1. **Front:** SPA React + Vite (TypeScript). O `vite build` gera arquivos estáticos, servidos pelo FastAPI
   (`StaticFiles` + fallback para `index.html`) no app privado da PER-30, nunca no túnel público. Em dev,
   o `vite dev` faz proxy de `/api` para o uvicorn. O front só fala com `/api/*`. Não acessa SQLite, Temporal
   nem Linear direto.
2. **Ao vivo:** polling. O log usa o cursor que já existe (`GET /api/sessions/{key}/log?cursor=` →
   `next_cursor`, `done`) e para quando `done`. As listas e o detalhe recarregam em intervalo fixo enquanto
   houver issue rodando. Sem SSE nem WebSocket.
3. **Gráficos:** componentes próprios em CSS/SVG (barra horizontal, barra empilhada, sparkline), com a
   paleta do DS (rampa verde `#B4EBD6 / #6ED6AF / #2E9C78`). Sem biblioteca de gráficos.
4. **Textos gerados da Usage** ("What drove the cost", a frase-resumo do topo e as notas dos painéis):
   gerados **por regra** a partir dos dados (tentativas, rodadas de fix, perguntas, conflito, % por etapa,
   share de cache), no backend. Vira issue de backend. O mock continua com os textos, anotados como "por regra".
5. **Card "5-hour window" (segue a sessão selecionada):** o card do detalhe da execução mostra a sessão
   selecionada na árvore, não a execução inteira, porque uma execução pode ter sessões Claude e Codex,
   por assinatura e por API key.
   - Sessão por assinatura (Claude ou Codex): a janela de 5 horas dessa assinatura, com a legenda do
     provedor (`Claude subscription · resets <hora>` ou `Codex subscription · resets <hora>`), coerente com
     o campo "5h window" da sessão.
   - Sessão por API key (sem janela): título `API key`, valor `$<custo da sessão>`, legenda
     `No 5-hour window (paid per token)`. Variante `Auth=API key` do card no Figma.
   - Sessão sem IA selecionada (ex.: `run_tests`, frame `117:4199`): o mock mantém a janela da última sessão
     de IA da execução.

   A API ainda não diz se a sessão foi por assinatura ou API key, então isso vira issue de backend (PER-72).
6. **Link para o Temporal UI:** volta como link discreto ("Open in Temporal") no detalhe da execução.
   A API já devolve `links.temporal` (`assemble._links`, `TEMPORAL_UI_URL`).
7. **"View diff":** com PR, aponta para `<pr_url>/files`. Sem PR, aponta para o compare da branch.
   A API já devolve `links.pr` e `links.compare`, e o front escolhe. Nada muda no backend.
8. **Stop / Stopped / Failed (textos):**
   - Diálogo Stop: "Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume."
   - Bloco Stopped: "Paused. Move the issue back to To Do to resume."
   - Failed: o texto de retomada (`retry_hint`) depende da etapa e vem pronto da API; o front só exibe.
     Em falha, `retry_hint` nunca é `null`. Textos exatos, uma variante do `Failed block` por etapa no mock:

     | Etapa | `retry_hint` |
     |---|---|
     | Planning | `Move the issue back to To Do to retry.` |
     | Implementation | `Move the issue back to In Progress to retry.` |
     | Review | `Move the issue back to In Review to retry.` |
     | Unknown (falha antes de a etapa ser gravada) | `Check the run in Temporal before retrying.` |

     Issue de backend: PER-71.

## Pendências do Figma (o que muda em cada frame)

| Pendência | Frame(s) | Mudança |
|---|---|---|
| Projects ainda é v2 | Projects `117:562` | Tirar "Export projects" e "Sample data". Preencher o "7-day cost" de cada card com valor e sparkline (a API já devolve a série de 7 dias). |
| Overview · Temporal unreachable | `312:5088` (era `144:3954`) | Refeito sobre o Overview v3 (`172:4147`), sem "Claude window" antigo, sem filtros e sem gráfico diário. `Alert` vermelho de Temporal fora do ar no topo. Card "Active issues" em `—` e tabela de ativas em estado vazio com o motivo (Temporal fora). Custo e merges com valor (vêm do SQLite). "Needs you" com a lista de perguntas, contador e badge âmbar (as perguntas vêm do SQLite, `events`); as ações de cada item (Answer e Approve merge) ficam desabilitadas, porque responder e aprovar são sinais ao workflow no Temporal. |
| Stepper do Project detail | `117:5149` ("Recent issues") | Usar o stepper da v3 (componente de pipeline das Executions) e estados variados por linha (não repetir "Running · attempt 3/5"). |
| Stop / Stopped | diálogo e bloco nas Executions (`214:5120`) e no detalhe (`117:4199` e variantes `141:*`) | Textos do item 8. |
| Failed | bloco Failed nas mesmas telas | Variante por etapa com o texto do item 8. |
| Textos da Usage | Usage v4 `237:5303` | Anotação "texto por regra (issue X)" ao lado dos textos. |
| Card 5h | detalhe `117:4199`, `117:4519`, `117:4841` | Segue a sessão selecionada (decisão 5): variante `Auth=API key` em `117:4519`, assinatura Codex em `117:4841`. |
| Temporal UI | detalhe `117:4199` | Link "Open in Temporal" discreto (menu "⋯" ou rodapé do cabeçalho). |
| View diff | onde aparece | Anotação: `<pr>/files` com PR, compare sem PR. |

Frames substituídos vão para uma seção "Archive". Usar instâncias do DS (`Toast`, `Alert`, stepper) e não
frames soltos. A paleta tem uma função por cor.

## Issues de backend (filhas da PER-24, relacionadas à GUI)

1. **[PER-70](https://linear.app/joao-vitor-zanardo/issue/PER-70) · Textos por regra da Usage:** "What drove the cost" por issue, a frase-resumo e as notas dos painéis em `/api/usage` e `/api/usage/issues`. Relacionada à PER-65.
2. **[PER-71](https://linear.app/joao-vitor-zanardo/issue/PER-71) · Dica de retomada no Failed:** campo na execução expandida e no detalhe com o status do Linear para tentar de novo, conforme a etapa. Relacionada às PER-59 e PER-60.
3. **[PER-72](https://linear.app/joao-vitor-zanardo/issue/PER-72) · Tipo de auth da sessão (assinatura ou API key):** gravar no `sessions` e expor no detalhe, para o card 5h. Relacionada à PER-60.

## O que fica para quem implementar

- O texto exato da seção "Stack definida" (curto, no estilo do `AGENTS.md`).
- O layout fino dos frames, desde que siga o DS e as decisões acima.
- Onde o link "Open in Temporal" fica no cabeçalho do detalhe.
