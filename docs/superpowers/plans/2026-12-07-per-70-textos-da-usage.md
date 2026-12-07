# PER-70 · Textos por regra da Usage — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/api/usage` devolve `summary` e `notes`, e cada item de `/api/usage/issues` devolve `drivers`, todos montados por regras determinísticas a partir do SQLite.

**Architecture:** Um módulo puro novo, `ui/usage_texts.py`, monta os textos a partir das `UsageSession` já carregadas e das linhas que `usage.issue_rows` já produz. A única leitura nova é o `reason` das perguntas do período (`usage_reads.question_reasons_between`). `usage_http.py` liga tudo. `usage_texts` importa de `usage`; `usage` não importa `usage_texts`, para evitar ciclo. Os `drivers` são aplicados às linhas da página (`with_drivers`) e não dentro de `issue_rows`.

**Tech Stack:** Python 3.12, FastAPI, SQLite (só leitura), `unittest`.

**Spec:** issue PER-70 (Linear) + `docs/superpowers/specs/2026-12-07-per-31-stack-do-front-design.md` (decisão 4). Textos de referência: frame Usage v4 do Figma (`237:5303`).

## Global Constraints

- Textos saem de regras determinísticas, sem chamada de IA.
- Período sem dados → `summary: null`, `notes` com valores `null` e `items: []`, sem erro.
- Cada regra tem teste com um cenário que a dispara e outro que não.
- Textos em inglês, como o resto da UI. Docs, comentários e commits em português.
- Só leitura (`reads.readonly`); nenhum `GET` altera o banco. Banco antigo (sem tabela ou coluna) = sem dados.
- Sem workflow, activity ou schema novo: sem deploy coordenado.
- Não editar `tests/ui_fixtures.py` (só importar dele); em `docs/architecture.md`, mexer só na seção da Usage.
- Commits: `feat: <descrição> (PER-70)` / `docs: ... (PER-70)`, com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Durante as tasks, rode só o módulo afetado; a suíte completa (`PYTHONPATH=src python3 -m tests.parallel`) só no fim.

## Review Focus

1. **Sessões só Codex (custo `None`):** `summary` vira `null` (custo total desconhecido), as regras de `% do custo` não disparam e as de contagem (fixes, rodadas, perguntas) disparam normalmente. Teste na Task 2 (`test_drivers_sem_custo`) e na Task 3 (`test_summary_sem_custo`).
2. **Issue sem linha em `issues` (sem backfill):** o `summary` usa o `issue_id` no lugar do identifier e projeto `None` não entra na regra do projeto mais caro. Teste na Task 3 (`test_summary_issue_sem_backfill`).
3. **Filtro ativo:** os textos usam as sessões filtradas (as mesmas dos cards); com `project=` só há um projeto, então a frase do projeto some. Teste na Task 3 (`test_usage_textos_com_filtro`).
4. **Pergunta com `reason` nulo ou banco sem a coluna `reason`:** conta como pergunta comum, sem erro. Teste na Task 1 (`test_motivos_banco_sem_reason`) e na Task 2 (`test_driver_perguntas_comuns`).
5. **Valores grandes:** dinheiro com separador de milhar (`$1,234.50`). Teste na Task 2 (`test_formatos`).

## Decisões para revisão

Tomadas sem o usuário (sessão de orquestração). Cada uma pode ser trocada sem mudar a estrutura do plano.

1. **`summary` é uma string simples**, sem marcação de negrito. O mock destaca valores em negrito; o front pode exibir sem negrito ou, numa issue futura, a API passa a devolver segmentos.
2. **`notes` tem duas chaves fixas, `by_kind` e `token_mix`**, cada uma `str | null`. São os dois painéis com nota no mock ("Where in the pipeline" e "Token mix by stage"). "Cost by project and stage" não tem nota no mock, então não ganha chave.
3. **`drivers` é uma lista de frases** (no máximo 2, `MAX_DRIVERS`), e o front junta com `"; "`. Lista facilita o layout e o teste.
4. **"Tentativas" = sessões `implement_fix`** (correções por teste vermelho). A coluna `sessions.attempt` (retry da activity no Temporal) não entra: ela mede falha de infraestrutura, não o que pesou no custo.
5. **"Red-test fix loop" = sessões `analyze_failure` + `implement_fix`** (por `activity` ou, na falta, pelo `session_kind` `analyze`/`fix`), como no texto do mock. A "first implementation pass" = `implement_plan` (ou kind `implement`).
6. **Sem "before green" / "approved in one round"**: a tabela de sessões não diz se a issue ficou verde nem se o review aprovou. O "straight path" fala só do que se sabe: `Straight path: no fix attempts, questions or extra review rounds`.
7. **Motivo das perguntas:** nova leitura `question_reasons_between`; `questions_between` fica como está (outras telas e testes dependem dele).
8. **Nomes das etapas em inglês** num dicionário próprio (`STAGE_NAMES`), já que `STAGE_LABELS` é em português e é usado no comentário do Linear.
9. **Limiares:** outlier = custo ≥ 2× a mediana (o rodapé do mock diz "Outlier = more than 2× the median issue"); etapa dominante na issue ≥ 60% com ≥ 2 etapas; pouco reuso de cache < 50% dos tokens de entrada vindos de cache; nota do cache ≥ 50% dos tokens em `cache_read`; fix loop "nearly as much" a partir de 75% da primeira implementação.
10. **Limites de 3 rodadas e 5 tentativas** importados de `review_workflow.MAX_REVIEW_ROUNDS` e `sessions.MAX_FIX_ATTEMPTS`, não copiados.

---

## Regras (referência das Tasks 2 e 3)

Formatos: dinheiro `f"${x:,.2f}"`; percentual `f"{x * 100:.0f}%"`; múltiplo `f"{m:.1f}×"`; plural com `s` (ou a forma dada) quando `n != 1`.

### `drivers` de uma issue (ordem = prioridade; corta em `MAX_DRIVERS = 2`)

Entradas: as sessões da issue no período, `rounds` (o valor já calculado na linha) e a lista de `reason` das perguntas da issue no período.

| # | Dispara quando | Texto |
|---|---|---|
| D1 | `n` sessões `implement_fix` (ou kind `fix`) ≥ 1 | `{n} red-test fix attempt(s)` |
| D2 | `rounds ≥ MAX_REVIEW_ROUNDS` | `Review hit the 3-round limit` |
| D2' | senão, `rounds ≥ 2` | `{rounds} review rounds` |
| D3 | `n` sessões `implement_review_fix` (ou kind `review_fix`) ≥ 1 | `{n} review fix(es)` |
| D4 | `"sensitive_merge"` nos motivos | `Sensitive file change needed confirmation before merge` |
| D5 | sessão `resolve_conflicts` (activity ou kind) | `Merge conflict resolved in a dedicated session` |
| D5' | senão, `"merge_conflict"` nos motivos | `Merge conflict needed a human answer` |
| D6 | `"fix_limit"` nos motivos | `Hit the 5-attempt fix limit and asked for help` |
| D7 | `n` motivos fora de `sensitive_merge`/`merge_conflict`/`fix_limit` (inclui `None`) ≥ 1 | `{n} question(s) waited on a human answer` |
| D8 | custo da issue conhecido, ≥ 2 etapas com sessão e a etapa mais cara ≥ 60% | `{Stage} took {p} of the cost` |
| D9 | tokens de entrada (`input + cache_write + cache_read`) > 0 e `cache_read` < 50% deles | `Low cache reuse ({p} of input read from cache)` |

Se nenhuma de D1–D7 disparar, `Straight path: no fix attempts, questions or extra review rounds` entra **primeiro** (D8/D9 podem vir depois dele, até o corte).

### `summary` (frases juntadas com espaço; `None` sem sessões ou com custo total `None`/0)

- **S1 (sempre):** `{Stage} takes {p} of the estimated cost` para a etapa de maior custo; se o fix loop tiver custo > 0, acrescenta `, and the red-test fix loop alone {money} ({p})`; termina com `.`.
- **S2:** com ≥ 2 projetos conhecidos (projeto não `None`) com custo, `{nome} is the most expensive project at {p}.` (nome = `project_name` ou o id).
- **S3:** se a issue mais cara tem custo ≥ `OUTLIER_MULTIPLE` × a mediana (`cost_stats`), `{identifier} cost {money}, {m} the median issue.` (identifier = `IssueRow.identifier` ou o `issue_id`).

### `notes`

- **`by_kind`:** fix loop com custo > 0 em `n` sessões. Com a primeira implementação (`implement_plan`) de custo > 0, razão `r = fix / first`: `r ≥ 1` → `more than the first implementation pass`; `r ≥ 0.75` → `nearly as much as the first implementation pass`; senão `{p} of the first implementation pass`. Texto: `Fix loop (analyze_failure + implement_fix) costs {money} across {n} session(s), {comparação}.`; sem primeira implementação com custo, termina em `session(s).`. Sem fix loop com custo → `None`.
- **`token_mix`:** tokens totais > 0 e `cache_read / total ≥ 0.5` → `Cache reads are most of the tokens but the cheapest kind, so stages are ranked by cost, not by token volume.`; senão `None`.

---

### Task 1: Motivos das perguntas no período

**Files:**
- Modify: `src/software_factory/ui/usage_reads.py` (nova função ao fim, ao lado de `questions_between`)
- Test: `tests/test_ui_usage_reads.py`

**Interfaces:**
- Produces: `question_reasons_between(conn: sqlite3.Connection | None, start: datetime, end: datetime) -> dict[str, list[str | None]]` — `reason` de cada pergunta (`events.kind = 'question'`, aberta ou fechada) com `created_at` em `[start, end)`, por issue, em ordem de `created_at`. Sem tabela `events` → `{}`; sem coluna `reason` → `None` em cada item.

- [ ] **Step 1: Testes que falham** em `tests/test_ui_usage_reads.py` (use `seed`/`question_event` de `tests.ui_fixtures`, sem editá-lo):
  - `test_motivos_das_perguntas`: perguntas `a` com `reason="sensitive_merge"` e `reason=None` no período, uma de `a` fora do período, um evento `kind="failure"` de `a` → `{"a": ["sensitive_merge", None]}`.
  - `test_motivos_banco_antigo`: `OLD_DDL` (sem `events`) → `{}`.
  - `test_motivos_banco_sem_reason`: cria `events` com DDL próprio sem a coluna `reason` e uma pergunta no período → `{"a": [None]}`.
- [ ] **Step 2:** `PYTHONPATH=src python3 -m unittest tests.test_ui_usage_reads` → FAIL (ImportError).
- [ ] **Step 3:** Implementar `question_reasons_between` com `_inside` e `_column(columns(conn, "events"), "reason")`.
- [ ] **Step 4:** Mesmo comando → PASS.
- [ ] **Step 5:** Commit `feat: motivos das perguntas na leitura da Usage (PER-70)`.

### Task 2: `drivers` por issue em `/api/usage/issues`

**Files:**
- Create: `src/software_factory/ui/usage_texts.py`
- Modify: `src/software_factory/ui/usage_http.py` (`_Snapshot`, `snapshot`, `usage_issues`)
- Test: `tests/test_ui_usage_texts.py` (novo), `tests/test_ui_usage_api.py`

**Interfaces:**
- Consumes: `question_reasons_between` (Task 1); `UsageSession`; `usage.sum_cost`; `MAX_REVIEW_ROUNDS` (`orchestration/review_workflow.py`), `MAX_FIX_ATTEMPTS` (`orchestration/sessions.py`).
- Produces, em `usage_texts.py`:
  - constantes `STAGE_NAMES = {"plan": "Planning", "implement": "Implementation", "review": "Review"}`, `MAX_DRIVERS = 2`, `OUTLIER_MULTIPLE = 2.0`, `STRAIGHT_PATH`, `FIX_LOOP_ACTIVITIES = ("analyze_failure", "implement_fix")`, `FIX_LOOP_KINDS = ("analyze", "fix")`;
  - `money(value: float) -> str`, `percent(share: float) -> str`, `stage_name(stage: str) -> str` (fora do dicionário, cru);
  - `is_fix_loop(session: UsageSession) -> bool`;
  - `drivers(sessions: list[UsageSession], rounds: int, reasons: list[str | None]) -> list[str]` — as regras D1–D9 da tabela acima;
  - `with_drivers(rows: list[dict], sessions: list[UsageSession], reasons: dict[str, list[str | None]]) -> list[dict]` — devolve cópias das linhas com `"drivers"`, usando as sessões de `row["issue_id"]` e `row["rounds"]`.
- `/api/usage/issues`: cada item ganha `drivers: list[str]`.

- [ ] **Step 1: Testes que falham** em `tests/test_ui_usage_texts.py`, com helper `us(...)` próprio no mesmo formato do de `tests/test_ui_usage.py` (key, issue, stage, cost, `activity`, `kind`, `tokens`). Um teste que dispara e um que não dispara por regra:
  - `test_formatos`: `money(1234.5) == "$1,234.50"`, `percent(0.456) == "46%"`, `stage_name("implement") == "Implementation"`, `stage_name("x") == "x"`.
  - `test_driver_fixes`: 5 `implement_fix` → começa com `"5 red-test fix attempts"`; 1 → `"1 red-test fix attempt"`; 0 → nenhum item com `"red-test"`.
  - `test_driver_rodadas`: `rounds=3` → contém `"Review hit the 3-round limit"`; `rounds=2` → `"2 review rounds"`; `rounds=1` → nada de `review round`.
  - `test_driver_review_fix`: 2 `implement_review_fix` → `"2 review fixes"`; 1 → `"1 review fix"`.
  - `test_driver_merge_sensivel`: motivos `["sensitive_merge"]` → contém `"Sensitive file change needed confirmation before merge"`; `["decision"]` → não contém.
  - `test_driver_conflito`: sessão `resolve_conflicts` → `"Merge conflict resolved in a dedicated session"`; só motivo `"merge_conflict"` → `"Merge conflict needed a human answer"`; sem nenhum → nenhum item com `"conflict"`.
  - `test_driver_limite_de_fix`: `["fix_limit"]` → `"Hit the 5-attempt fix limit and asked for help"`.
  - `test_driver_perguntas_comuns`: `["decision", None]` → `"2 questions waited on a human answer"`; `["sensitive_merge"]` → nenhum item com `"waited"`.
  - `test_driver_etapa_dominante`: plan 1.0 + implement 9.0 (sem outras regras) → `["Straight path: …", "Implementation took 90% of the cost"]`; só implement → sem `"took"`; implement 5.0 + review 5.0 → sem `"took"`.
  - `test_driver_cache`: tokens `TokenCounts(8, 1, 1, 1)` → contém `"Low cache reuse (10% of input read from cache)"`; `TokenCounts(1, 1, 1, 8)` → não contém.
  - `test_driver_caminho_direto`: só `implement_plan`, `rounds=1`, sem motivos → `drivers[0] == STRAIGHT_PATH`; com um `implement_fix` → `STRAIGHT_PATH` ausente.
  - `test_driver_corta_em_dois`: 5 fixes, `rounds=3`, `["sensitive_merge"]` → `["5 red-test fix attempts", "Review hit the 3-round limit"]`.
  - `test_drivers_sem_custo`: sessões com `cost=None` em duas etapas e 2 `implement_fix` → `"2 red-test fix attempts"` presente e nenhum `"took"`.
  - `test_with_drivers`: duas linhas (`issue_id` `a`, `b`) → cada uma ganha a lista certa e as linhas originais não mudam.
- [ ] **Step 2: Teste de API que falha** em `tests/test_ui_usage_api.py`, `test_issues_drivers`: `seed` com uma issue de 2 sessões `implement_fix` e uma pergunta `reason="sensitive_merge"` no período → `items[0]["drivers"] == ["2 red-test fix attempts", "Sensitive file change needed confirmation before merge"]`; `test_sem_banco` passa a conferir `items == []`.
- [ ] **Step 3:** `PYTHONPATH=src python3 -m unittest tests.test_ui_usage_texts tests.test_ui_usage_api` → FAIL.
- [ ] **Step 4:** Implementar `usage_texts.py` (docstring em português dizendo que os textos saem por regra, sem IA, PER-70) e ligar em `usage_http.py`: `_Snapshot.reasons` lido por `question_reasons_between`; em `usage_issues`, `with_drivers` só sobre a fatia da página.
- [ ] **Step 5:** Mesmo comando + `tests.test_ui_usage` → PASS.
- [ ] **Step 6:** Commit `feat: what drove the cost por issue na Usage (PER-70)`.

### Task 3: `summary` e `notes` em `/api/usage`, mais docs

**Files:**
- Modify: `src/software_factory/ui/usage_texts.py`, `src/software_factory/ui/usage_http.py` (`usage`)
- Modify: `docs/architecture.md` (só a seção "API de leitura da UI (PER-29, parte 3: Usage)")
- Test: `tests/test_ui_usage_texts.py`, `tests/test_ui_usage_api.py`

**Interfaces:**
- Consumes: `usage.sum_cost`, `usage.by_project`, `usage.issue_costs`, `usage.cost_stats`, `usage._group`/`_stage_order` (pode usar os privados ou expor como públicos; não duplicar); `is_fix_loop`, `money`, `percent`, `stage_name` (Task 2).
- Produces:
  - `summary(sessions: list[UsageSession], issues: dict[str, IssueRow]) -> str | None` — S1–S3.
  - `notes(sessions: list[UsageSession]) -> dict[str, str | None]` — chaves `by_kind` e `token_mix`.
  - `/api/usage` ganha `"summary"` e `"notes"`, calculados sobre as sessões filtradas (`chosen`).

- [ ] **Step 1: Testes que falham** em `tests/test_ui_usage_texts.py`. Fixture `SUMMARY_SESSIONS`: issue `a` (PER-1, projeto `p1` "Atlas") com `plan` 1.0, `implement_plan` 2.0, `implement_fix` 3.0, `analyze_failure` 2.0; issue `b` (PER-2, `p2` "Commerce") com review 1.0; issue `c` (PER-3, `p2`) com `implement_plan` 1.0.
  - `test_summary_completo`: `== "Implementation takes 80% of the estimated cost, and the red-test fix loop alone $5.00 (50%). Atlas is the most expensive project at 80%. PER-1 cost $8.00, 8.0× the median issue."`
  - `test_summary_sem_fix_loop`: sem as sessões `implement_fix`/`analyze_failure` → S1 termina em `"of the estimated cost."` sem `"fix loop"`.
  - `test_summary_um_projeto`: só issues de `p2` → sem `"most expensive project"`.
  - `test_summary_sem_outlier`: três issues de custo 1.0 → sem `"the median issue"`.
  - `test_summary_issue_sem_backfill`: issue `x` fora de `issues`, custo 9.0, mais duas de 1.0 → termina em `"x cost $9.00, 9.0× the median issue."` e o projeto `None` não aparece.
  - `test_summary_vazio`: `summary([], {}) is None`.
  - `test_summary_sem_custo`: sessões todas `cost=None` → `None`.
  - `test_nota_fix_loop`: `notes(SUMMARY_SESSIONS)["by_kind"] == "Fix loop (analyze_failure + implement_fix) costs $5.00 across 2 sessions, more than the first implementation pass."`; fix loop 2.4 contra `implement_plan` 3.0 → `"nearly as much as the first implementation pass"`; 1.5 contra 3.0 → `"50% of the first implementation pass"`; sem `implement_plan` → termina em `"across 2 sessions."`; sem fix loop → `None`.
  - `test_nota_cache`: tokens `TokenCounts(1, 1, 1, 10)` → `token_mix` igual ao texto do cache; `TokenCounts(1, 2, 3, 4)` → `None`.
  - `test_notas_vazias`: `notes([]) == {"by_kind": None, "token_mix": None}`.
- [ ] **Step 2: Testes de API que falham** em `tests/test_ui_usage_api.py`:
  - `test_usage_textos`: semear sessões que disparam S1 e as duas notas (`implement_plan` e `implement_fix` com custo; `tokens=TokenCounts(1, 1, 1, 10)`, porque o default de `session_record` tem só 40% em `cache_read`) → `summary` começa com `"Implementation takes"` e `notes["by_kind"]`/`notes["token_mix"]` não são `None`.
  - `test_usage_textos_com_filtro`: duas issues em projetos diferentes; sem filtro o `summary` contém `"most expensive project"`; com `project=p1`, não contém.
  - `test_sem_banco` e um período sem sessões (`period=today` com dados só de 10 dias atrás) → `summary is None` e `notes == {"by_kind": None, "token_mix": None}`.
- [ ] **Step 3:** `PYTHONPATH=src python3 -m unittest tests.test_ui_usage_texts tests.test_ui_usage_api` → FAIL.
- [ ] **Step 4:** Implementar `summary` e `notes`; em `usage`, adicionar `"summary": summary(chosen, data.issues)` e `"notes": notes(chosen)` à resposta.
- [ ] **Step 5:** Mesmo comando → PASS.
- [ ] **Step 6: Docs.** Na seção da Usage em `docs/architecture.md`: incluir `summary`/`notes` em `/api/usage` e `drivers` em `/api/usage/issues` na lista de rotas; novo item **Textos por regra (PER-70)** em `ui/usage_texts.py`, resumindo as regras (D1–D9, S1–S3, as duas notas), os limiares, o corte em 2 e que os textos usam as sessões filtradas; trocar "Sem deploy coordenado" para dizer que a PER-70 também não muda workflow, activity nem schema. Acrescentar `usage_texts.py` na árvore de `src/` (perto da linha de `usage_reads.py`). README: só se citar as rotas da Usage (hoje não cita).
- [ ] **Step 7:** Suíte completa `PYTHONPATH=src python3 -m tests.parallel` → tudo verde.
- [ ] **Step 8:** Commit `feat: resumo e notas por regra na Usage (PER-70)` (código, testes e docs juntos).
