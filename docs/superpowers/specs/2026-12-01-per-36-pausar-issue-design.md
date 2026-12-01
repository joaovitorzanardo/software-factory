# PER-36: pausar e retomar a execução de uma issue

## Intenção

A pessoa precisa parar a fábrica numa issue **sem perder o trabalho feito** e retomar quando
quiser. Motivos: economizar a janela de uso do Claude, corrigir algo na issue ou no repo antes de
continuar, ou liberar a fila para outra issue. Por isso a parada é **imediata** (mata a sessão no
meio, não espera a próxima checagem de status) e a retomada **reaproveita** o que já está no
GitHub: plano, checkpoints `wip:` e PR.

- **Pausar:** mover a issue para `Paused`.
- **Retomar:** mover a issue para `To Do`. Ela volta para a fila e continua da etapa em que parou,
  com a branch atualizada com a branch default.

## Objetivos

- `Paused` interrompe na hora o `plan-`, `implement-` ou `review-issue-<id>` que estiver rodando,
  sem desfazer `factory/<ID>` nem a PR.
- `To Do` numa issue já planejada não replaneja. Ela segue para a implementação ou para a review.
- Antes de implementar ou revisar, `factory/<ID>` recebe um merge da branch default. Conflito é
  resolvido por uma sessão do Claude.

## Não objetivos

- Guardar o estado em memória do workflow pausado: contador de tentativas, clarificações e
  pergunta pendente. A retomada recomeça a contagem, como quando alguém responde a uma pergunta de
  travamento.
- Salvar o trabalho não commitado da sessão interrompida. Vale o último checkpoint empurrado.
- Reconciliar o webhook de `Paused` perdido com o servidor fora. A limitação é a mesma do
  cancelamento.

## Anti-objetivos

- Força push em `factory/<ID>`: continua proibido.
- A retomada replanejar por cima de um plano existente, ou falhar com "branch já existe".
- Uma issue pausada ficar com workflow aberto no Temporal.

## Abordagens consideradas

- **A. Pausa sem estado guardado (escolhida).** A pausa encerra os workflows. A retomada lê o que
  existe no GitHub e despacha a etapa certa. Nada fica rodando durante a pausa e o deploy não
  precisa esperar issues pausadas.
- **B. Workflow em espera.** Um signal de pausa mata o sandbox e o workflow espera um signal de
  retomada. Mantém o estado em memória, mas deixa o workflow aberto por tempo indefinido, e toda
  mudança de código dos workflows passaria a esperar issues pausadas. Descartada.
- **Atualizar a branch: merge, e não rebase (decisão da pessoa).** Rebase exige
  `--force-with-lease` e quebra a regra de nunca fazer force push. Como a PR sai em squash, o
  histórico final é o mesmo.

## Design

### 1. Pausa (`PauseIssueWorkflow`)

- **Gatilho:** `should_pause` em `events.py`. É um `update` com `stateId` em `updatedFrom`,
  `data.state.name == "Paused"` (case-insensitive, constante `STATE_PAUSED`) e label de gatilho.
  Ordem de despacho: **cancelamento > pausa** > planejamento > implementação > review > desbloqueio.
- O workflow tem id `pause-issue-<issue.id>`. Se já estiver rodando, responde `duplicate`; com o
  Temporal fora, 503. Ele é iniciado por um `start_pause_workflow` em `dispatch.py`, no mesmo
  molde de `start_cancel_workflow`.
- **Sequência:**
  1. `stop_issue_workflows`, reaproveitado sem mudança. O `kill_sandbox` do `finally` de cada
     workflow continua rodando.
  2. `post_comment`, só se algo foi parado. O comentário lista as etapas interrompidas
     (Planejamento, Implementação, Review), diz que `factory/<ID>` e a PR foram mantidas, que a
     pergunta pendente (se havia) foi descartada e que, para retomar, é preciso mover para `To Do`.
  3. `publish_token_usage`, só se algo foi parado.
- O `PauseIssueWorkflow` não resolve o repo e não toca no GitHub.
- **Guardas existentes cobrem a pausa:**
  - o move final do plano só sai de `In Planning`;
  - o da implementação só sai de `In Progress`;
  - as activities que escrevem no GitHub usam `WAIT_CANCELLATION_COMPLETED` +
    `raise_if_cancelled()`.

### 2. Retomada (`PlanIssueWorkflow` vira o roteador de `To Do`)

- Logo depois de `unfinished_blockers` e `resolve_target`, e **antes** do move para
  `In Planning`, o workflow olha o GitHub:
  1. **PR aberta de `factory/<ID>`** (`pull_request_info`): move `To Do → In Review` com
     `from_state=To Do`. O webhook inicia a review.
  2. **Plano commitado** (`plan_exists`): move `To Do → In Progress` com `from_state=To Do`. O
     webhook inicia a implementação.
  3. **Nenhum dos dois:** planeja como hoje.
- Nos casos 1 e 2 o workflow devolve `PlanResult` com um campo novo, `resumed` (a etapa para a qual
  a issue foi), e não cria sandbox.
- Se a issue não estava em `To Do` (por exemplo, recebeu a label em outro status), o move com
  guarda não acontece e o workflow só loga.
- A issue bloqueada continua bloqueada: a checagem de bloqueadores vem antes.
- A reconciliação do startup já trata `To Do` como `plan`, então uma retomada perdida é recuperada
  pelo mesmo caminho.

### 3. Atualizar `factory/<ID>` com a branch default

- **Nova activity `sync_branch`** em `GitHubActivities`. Ela usa a API de merge do GitHub
  (`POST /repos/{repo}/merges`, com `base=factory/<ID>`, `head=<default>` e mensagem
  `merge: <default> em factory/<ID>`). O merge é feito no servidor, sem sandbox no caso comum.
  - 201 → `merged` (novo sha);
  - 204 → `up_to_date`;
  - 409 → `conflict`;
  - outros 4xx falham sem retry;
  - 5xx e rate limit propagam para o retry.
- A activity é idempotente: depois de um merge feito, o retry recebe 204. O retorno é
  `SyncResult(status, head_sha)`. O `GitHubClient` ganha um `merge_branches`.
- **Conflito → nova sessão `resolve_conflicts`** em `SandboxActivities`, num sandbox próprio:
  1. clone completo de `factory/<ID>`, sem token no `origin` como nos outros clones. O
     `--depth 50` pode não alcançar o merge-base;
  2. fetch da branch default pela URL autenticada;
  3. o orquestrador roda `git merge --no-commit origin/<default>`;
  4. o Claude roda em bypass, com o prompt de resolver os marcadores preservando a intenção dos dois
     lados, mais as proibições de sempre: testes, `.factory.toml`, `.claude/`, sem push;
  5. o orquestrador confere que não sobrou arquivo em conflito (`git diff --name-only
     --diff-filter=U` vazio e nenhum `<<<<<<<` nos arquivos que estavam em conflito);
  6. o orquestrador faz o commit do merge (dois pais) e o push sem force, com `ls-remote` antes,
     como `commit_implementation`.
  - Os testes **não** rodam aqui: a sessão seguinte (implementação ou rodada de review) roda o
    `test_command` em seguida.
  - Se a sessão não resolve o conflito ou falha, vira pergunta no Linear (`_ask` do
    `SessionWorkflow`). A resposta tenta o sync de novo.
- **Onde roda:**
  - `ImplementIssueWorkflow`: depois de `plan_exists` e antes de `_implement_session`.
  - `ReviewIssueWorkflow`: no início de cada rodada, antes de clonar o head, para que o sha
    revisado já inclua a branch default.
  - Roda **sempre**, não só após pausa: a issue parada esperando resposta também se beneficia. Para
    uma branch recém-planejada é um 204.
- A sessão de conflito conta tokens na etapa do workflow que a chamou (`Implementação` ou
  `Review`).

### 4. Configuração e docs

- O status `Paused` precisa existir no time do Linear onde a fábrica roda. Recomendado: tipo
  `started` ou `backlog`, mas nunca `canceled`/`completed`, que disparam outros fluxos. Como a
  pausa não move a issue, não há validação de status.
- CLAUDE.md e README: gatilho, ordem de despacho, retomada, sync e a nota de deploy.
- **Deploy:** muda a sequência do `PlanIssueWorkflow`, do `ImplementIssueWorkflow` e do
  `ReviewIssueWorkflow`. Só pode ser feito sem nenhum `plan-`, `implement-` ou `review-issue-*`
  rodando.

## Casos de borda decididos

- **Pausar em `To Do` ou `In Planning`:** o planejamento é interrompido e nada é commitado. A
  retomada planeja do zero.
- **Pausar no meio de `commit_plan` ou `open_pull_request`:** a activity termina e o workflow para.
  A retomada vê o plano ou a PR e segue.
- **Resposta (reply) a uma pergunta feita antes da pausa:** é ignorada pelo workflow novo, porque o
  `question_id` não confere.
- **PR já mergeada** (pausa entre o merge e o `Done`), _decisão minha_: o roteador checa
  `find_merged_pull` antes do `plan_exists`. Se a PR já foi mergeada, comenta que a issue já foi
  entregue e não move nem planeja.
- **Webhook de `Paused` perdido:** implementação e review param na próxima checagem de status. O
  planejamento termina e a guarda mantém `Paused`.

## Fica para quem implementa

- O texto exato dos comentários e do prompt de `resolve_conflicts`.
- Se `resolve_conflicts` reaproveita `commit_implementation` (com um modo "concluir merge") ou
  ganha um commit próprio.
- Os nomes dos campos novos (`PlanResult.resumed`, `SyncResult`) e o lugar das constantes.
- Um comentário opcional na retomada ("retomando na implementação"), se ficar barato.
