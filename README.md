# Software Factory

## O que é

Uma "fábrica de software" experimental: a ideia é que uma tarefa escrita no Linear vire código
pronto para revisão sem que ninguém precise programar à mão.

O caminho completo que queremos automatizar é:

1. alguém cria uma issue no Linear descrevendo uma funcionalidade ou um bug;
2. a fábrica escreve um **plano** de como resolver;
3. a fábrica **implementa** o plano;
4. a fábrica abre um **Pull Request** no GitHub, revisa o código, corrige o que for preciso e faz o merge.

Hoje (fase de teste) a fábrica faz as quatro etapas: ela recebe a issue, escreve o plano e salva
esse plano numa branch do repositório; quando a issue entra em `In Progress`, implementa o plano,
roda os testes e, se ficarem vermelhos, entra num loop de análise e correção até ficarem verdes;
só então abre o PR e move a issue para `In Review`. Em `In Review`, revisa a PR, corrige o que a
review apontar e, aprovada, faz o merge **sem humano** (salvo arquivos sensíveis, que pedem
confirmação enquanto `FACTORY_CONFIRM_SENSITIVE_FILES` não for `false`) e move a issue para `Done`. Dúvidas grandes viram comentário na issue, e a resposta é
um reply nesse comentário. Achados da review que não bloqueiam o merge podem virar issues de
follow-up no Linear.

Mover a issue (com label `Feature`/`Bug`) para um status do tipo `Canceled` interrompe a fábrica: cancela as etapas em andamento, fecha a PR aberta e apaga a branch `factory/<ID>` (uma PR já mergeada não é revertida).

Para **pausar** sem perder o trabalho, mova a issue para `Paused` (o status precisa existir no
time; use um tipo `started` ou `backlog`, nunca `canceled`/`completed`): a etapa em andamento para
na hora, e `factory/<ID>` e a PR ficam. Para **retomar**, mova para `To Do`: issue com PR aberta
vai para `In Review`, com plano commitado vai para `In Progress` (sem replanejar). Antes de
implementar e no início de cada rodada de review, `factory/<ID>` recebe um merge da branch default
(feito pelo GitHub; conflito é resolvido por uma sessão do Claude e, se ela não conseguir, vira
pergunta na issue).

Além disso, ao subir, o servidor de webhooks **reconcilia** as issues cujos eventos se perderam
enquanto ele estava fora, e o worker pode mandar um **email** quando a sessão do Claude passa de
80% da janela de uso. Cada etapa publica na issue um comentário com os tokens e o custo
estimado das sessões do Claude.

Não há repo fixo: cada issue é resolvida para o repo linkado no seu projeto do Linear, com o
comando de testes vindo do `.factory.toml` desse repo (ver [Repo de cada projeto](#repo-de-cada-projeto)).

Quem faz o trabalho "inteligente" é o **Claude Code**, rodando dentro de uma máquina isolada e
descartável (sandbox do **E2B**). Quem coordena os passos, tenta de novo quando algo falha e
garante que nada fique pela metade é o **Temporal**.

## Como funciona hoje

São três processos: o **servidor de webhooks** (FastAPI), que recebe os eventos do Linear e
inicia workflows no Temporal; o **servidor do Temporal**, que guarda o estado de cada workflow; e
o **worker**, que executa os workflows e as activities (Linear, GitHub, E2B, email, SQLite de tokens). O status da
issue no Linear é o que move a fábrica de uma etapa para a outra:

`To Do` → `In Planning` → `In Progress` → `In Review` → `Done`

| Workflow | Id | Começa quando | Termina |
| --- | --- | --- | --- |
| `PlanIssueWorkflow` | `plan-issue-<issue id>` | issue com label `Feature`/`Bug` entra em `To Do`, ou é criada com a label / recebe uma fora de Backlog/Triage | plano commitado; issue em `In Progress` |
| `ImplementIssueWorkflow` | `implement-issue-<issue id>` | issue entra em `In Progress` | testes verdes, PR aberta; issue em `In Review` |
| `ReviewIssueWorkflow` | `review-issue-<issue id>` | issue entra em `In Review` | PR mergeada (squash); issue em `Done` |
| `CancelIssueWorkflow` | `cancel-issue-<issue id>` | issue (com label) entra em status do tipo `canceled` | etapas paradas, PR fechada e `factory/<ID>` apagada |
| `PauseIssueWorkflow` | `pause-issue-<issue id>` | issue (com label) entra em `Paused` | etapas paradas; `factory/<ID>` e PR mantidas |
| `UnblockDependentsWorkflow` | `unblock-dependents-<issue id>` | issue (com ou sem label) entra em status do tipo `completed` | planejamento iniciado nos dependentes liberados |
| `ReconcileIssuesWorkflow` | `reconcile-issues` | startup do servidor de webhooks | workflows perdidos iniciados |
| `UsageAlertWorkflow` | `usage-alert-five-hour-<resetsAt>` | sessão do Claude passa de 80% da janela de 5h | email enviado |

### Visão geral

```mermaid
flowchart LR
    L[("Linear<br/>issues e comentários")]
    subgraph SRV["Servidor de webhooks · FastAPI"]
        WH["POST /webhooks/linear"]
        ST["startup: reconciliação"]
    end
    T[("Temporal<br/>localhost:7233")]
    subgraph WK["Worker do Temporal"]
        WF["Workflows<br/>Plan · Implement · Review<br/>Reconcile · UsageAlert"]
        AC["Activities"]
    end
    E2B["Sandbox E2B<br/>Claude Code + git<br/>um por sessão"]
    GH[("GitHub<br/>repo do projeto · GitHub App")]
    M["Email SMTP<br/>aviso de 80% da sessão"]
    DB[("SQLite<br/>tokens por sessão")]

    L -- "webhook: issue criada ou atualizada,<br/>reply num comentário" --> WH
    WH -- "inicia workflow ou<br/>envia signal human_answer" --> T
    ST -- "inicia ReconcileIssuesWorkflow" --> T
    T <--> WF
    WF --> AC
    AC -- "cria, executa e destrói" --> E2B
    E2B -- "clone e push da<br/>branch factory/IDENTIFIER" --> GH
    AC -- "GraphQL: status, comentários,<br/>issues de follow-up, varredura" --> L
    AC -- "REST com token de instalação:<br/>.factory.toml, plano, PR, merge" --> GH
    AC -- "grava tokens" --> DB
    AC -. "opcional" .-> M
```

### Ciclo de uma issue

```mermaid
flowchart TD
    A(["Pessoa cria ou edita issue no Linear<br/>com label Feature ou Bug"]) --> W{"Webhook do Linear<br/>assinatura e timestamp válidos?"}
    W -- "não" --> W0(["401 / 400"])
    W -- "evento sem gatilho" --> W1(["200 ignored"])
    W -- "status mudou para To Do, ou issue<br/>criada / label adicionada<br/>fora de Backlog/Triage" --> P0
    W -- "status mudou para<br/>In Progress" --> I0
    W -- "status mudou para<br/>In Review" --> R0
    W -- "reply num comentário" --> SIG(["signal human_answer para os<br/>workflows de planejamento, implementação e review"])

    subgraph PLAN["PlanIssueWorkflow"]
        P0[["Resolve o repo da issue"]] --> P0b["To Do → In Planning<br/>só se estiver em To Do"]
        P0b --> P1["Sandbox: clona o repo da issue"]
        P1 --> P2["Claude Code escreve o plano<br/>skill writing-plans"]
        P2 --> P3["Commit e push do plano em<br/>factory/IDENTIFIER"]
        P3 --> P4["Destrói o sandbox<br/>sempre, mesmo em falha"]
        P4 --> P4b["Anexa o pin factory/IDENTIFIER<br/>e publica o comentário de tokens"]
        P4b --> P5["Move para In Progress"]
    end

    P5 -. "webhook de status" .-> W

    subgraph IMPL["ImplementIssueWorkflow"]
        I0{"Ainda em<br/>In Progress?"} -- "não" --> I0x(["Encerra"])
        I0 -- "sim" --> I0r[["Resolve o repo da issue"]]
        I0r --> I1{"Plano existe em<br/>factory/IDENTIFIER?"}
        I1 -- "não" --> I1x(["Volta para In Planning"])
        I1 -- "sim" --> I2["Sandbox: Claude Code<br/>implementa o plano"]
        I2 --> I3{"test_command<br/>verde?"}
        I3 -- "não" --> FIX1[["Loop de correção"]]
        FIX1 --> I4
        I3 -- "sim" --> I4["Commit e push na branch"]
        I4 --> I5["Abre o Pull Request"]
        I5 --> I5b["Publica o comentário de tokens"]
        I5b --> I6["Move para In Review"]
    end

    I6 -. "webhook de status" .-> W

    subgraph REV["ReviewIssueWorkflow"]
        R0{"Ainda em<br/>In Review?"} -- "não" --> R0x(["Encerra"])
        R0 -- "sim" --> R0r[["Resolve o repo da issue"]]
        R0r --> R0p{"PR aberta de<br/>factory/IDENTIFIER?"}
        R0p -- "não" --> R0x
        R0p -- "sim" --> R1{"test_command verde<br/>no head da PR?"}
        R1 -- "não" --> FIX2[["Loop de correção"]]
        FIX2 --> R1
        R1 -- "sim" --> R2["Lentes correctness e security<br/>em paralelo; triagem só se ambíguo"]
        R2 --> R3["Follow-ups no Linear<br/>e comentário de resumo"]
        R3 --> R4{"Decisão da triagem"}
        R4 -- "ask" --> R4q["Pergunta no Linear<br/>e espera o reply"]
        R4q --> R1
        R4 -- "fix" --> R5["Sandbox: corrige,<br/>roda os testes e faz push"]
        R5 --> R1
        R4 -- "só issue, note<br/>ou reject" --> R6{"Arquivos sensíveis no diff<br/>e confirmação ligada?"}
        R6 -- "sim" --> R7["Pergunta no Linear<br/>e espera a confirmação"]
        R7 --> R8
        R6 -- "não" --> R8["Merge squash<br/>no sha revisado"]
        R8 -- "head mudou" --> R1
        R8 -- "merge feito" --> R9(["Move para Done e fecha o<br/>comentário de tokens com o Total"])
    end
```

"Resolve o repo" usa o pin anexado à issue ou, sem ele, o link do projeto e o `.factory.toml`; se
falhar, o workflow comenta o motivo na issue e falha.

Depois de `MAX_REVIEW_ROUNDS = 3` rodadas sem merge, ou se o GitHub recusar o merge (conflito,
branch protection), a review também pergunta no Linear antes de seguir.

### Loop de correção

Usado pela implementação e pela review sempre que o `test_command` do `.factory.toml` fica vermelho. Cada sessão
(análise ou correção) roda num sandbox novo e deixa um checkpoint `wip` na branch.

```mermaid
flowchart LR
    V(["Testes vermelhos<br/>checkpoint wip na branch"]) --> S{"Issue segue no<br/>status da etapa?"}
    S -- "não" --> X(["Para, sem PR e sem merge"])
    S -- "sim" --> N{"5 correções<br/>seguidas sem verde?"}
    N -- "sim" --> Q["Pergunta no Linear<br/>e espera o reply"]
    N -- "não" --> A["Sandbox: análise da falha<br/>skill systematic-debugging"]
    Q --> A
    A -- "dúvida que só<br/>uma pessoa resolve" --> Q
    A -- "análise e plano<br/>de correção" --> F["Sandbox: corrige,<br/>roda os testes e faz push"]
    F -- "vermelho" --> S
    F -- "verde" --> G(["Volta à etapa"])
```

Toda pergunta vira um comentário na issue; a resposta é um **reply na thread desse comentário**.
Sem resposta em 7 dias o workflow falha. Para parar uma etapa, mova a issue para fora do status
dela.

**Orçamento e estagnação (PER-49):** antes de cada sessão, a factory confere quanto a execução
atual da etapa já gastou (custo em US$ e fatia da janela de 5h, limites `FACTORY_BUDGET_*`). Passou
do limite: pergunta no Linear antes de abrir outra sessão. Cada resposta libera mais um bloco do
mesmo tamanho (2× o limite, depois 3×...) e entra como orientação nas próximas sessões. O orçamento
recomeça quando a issue sai do status e volta. No loop de correção, duas correções seguidas que
terminam com os mesmos testes vermelhos e o mesmo erro (ignorando números, endereços e caminhos
temporários) viram pergunta antes das 5 tentativas; a resposta reinicia as duas contagens.

Se o worker cai ou é desligado no meio de uma sessão, o trabalho dela vira um checkpoint
`wip: ... (sessão interrompida)` e a sessão se repete num sandbox novo, sem contar tentativa. Depois
de 3 interrupções seguidas na mesma sessão, o workflow pergunta no Linear antes de repetir.

## Requisitos

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- [Temporal CLI](https://docs.temporal.io/develop/python/set-up-your-local-python)
- Node 22+ (só para o front em `frontend/`; a imagem Docker já faz o build)

## Setup

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env   # preencha os segredos (ver abaixo)
```

## Docker (tudo com um comando)

```bash
cp .env.example .env                       # preencha os segredos
mkdir -p secrets && cp <sua-key>.pem secrets/github-app.pem
docker compose up --build
```

Sobe o Temporal (dev server com SQLite em volume; Web UI em http://localhost:8233), ajusta a
retenção do namespace `default` para 30 dias, o worker e o servidor de webhooks (porta `8000`) e, com `FACTORY_API_TOKEN`, a API privada e a UI (porta `8001`, publicada só em `127.0.0.1`).
O compose sobrescreve `TEMPORAL_ADDRESS`, `GITHUB_APP_PRIVATE_KEY_PATH` e `TOKEN_USAGE_DB` (o worker e a `api` compartilham o volume `token-data` e o mesmo SQLite; a CLI de provedores roda no
container do worker, ver "Provedores de IA"); o resto
vem do `.env`. Para expor o webhook ao Linear, `docker compose --profile tunnel up` sobe também um
túnel ngrok com domínio fixo: defina `NGROK_AUTHTOKEN` e `NGROK_DOMAIN` (o domínio estático do painel
do ngrok) no `.env` e cadastre `https://<NGROK_DOMAIN>/webhooks/linear` no Linear uma vez só; a URL
não muda entre subidas. As requisições recebidas aparecem em http://localhost:4040. O túnel só encaminha a porta `8000` (`/webhooks/linear` e `/health`); a `8001` nunca passa por ele.

Parar com `docker compose down` (ou `stop`) salva o trabalho das sessões em andamento: o worker
recebe SIGTERM, encerra a IA e empurra um checkpoint `wip` (cabe nos 90 s de `stop_grace_period`).
Ao subir de novo, a sessão retoma do checkpoint.

Para usar o Codex com a conta ChatGPT por `CODEX_AUTH_FILE`, copie o `~/.codex/auth.json` para
`secrets/codex/auth.json` (o diretório `./secrets/codex` é montado gravável em `/codex` no worker e na `api`, que com `FACTORY_API_TOKEN` só o lê) e
defina `CODEX_AUTH_FILE=/codex/auth.json` no `.env`. Monta-se o diretório, não o arquivo, porque o
worker grava o token renovado com `os.replace`, que não funciona sobre um arquivo montado. O diretório
precisa ser gravável pelo usuário do container; `secrets/` já está no `.gitignore`.

## Temporal (servidor local)

Em um terminal separado:

```bash
temporal server start-dev --db-filename temporal.db
```

Sem `--db-filename` o histórico fica em memória e some quando o servidor reinicia. O namespace
`default` do servidor de dev guarda workflows fechados por **24h**. As duas coisas afetam a
[reconciliação no startup](#reconciliação-no-startup). Para recuperar eventos de paradas mais
longas, aumente a retenção uma vez:

```bash
temporal operator namespace update --namespace default --retention 30d
```

- Temporal Service: `localhost:7233`
- Web UI: http://localhost:8233

### Search attributes do estado das issues

O worker registra os sete atributos `Factory*` (`FactoryIssueIdentifier`, `FactoryStage`,
`FactoryAttempt`, `FactoryActivity`, `FactoryWaiting`, `FactoryWaitingReason`, `FactoryOutcome`) no
namespace ao subir, antes de ouvir a fila; não há passo manual no servidor local nem no compose.
O Temporal Cloud não aceita o registro pelo operator service: lá, registre os sete à mão antes de
subir o worker. Exemplo de busca:

```bash
temporal workflow list --query 'FactoryWaiting = true'
```

## Variáveis de ambiente

| Variável | Usada por | Descrição |
| --- | --- | --- |
| `LINEAR_WEBHOOK_SECRET` | webhook | signing secret do webhook do Linear |
| `HOST` / `PORT` | webhook | bind do app público: `/webhooks/linear` e `/health` (default `0.0.0.0:8000`; é o que o túnel encaminha) |
| `UI_HOST` / `UI_PORT` | webhook | bind do app privado, com todo `/api/*` (default `127.0.0.1:8001`). `UI_PORT` igual a `PORT` impede o servidor de subir. No compose, `UI_HOST` é `0.0.0.0` dentro do container e a porta é publicada só em `127.0.0.1` |
| `TEMPORAL_ADDRESS` | ambos | default `localhost:7233` |
| `TASK_QUEUE` | ambos | default `software-factory` |
| `E2B_API_KEY` | worker | chave da API do E2B |
| `E2B_TEMPLATE` | worker | template do sandbox (default `claude`) |
| `ANTHROPIC_API_KEY` | worker | opcional: auth do Claude Code via API (cobrança por token). Vence a credencial do banco; veja "Provedores de IA" |
| `CLAUDE_CODE_OAUTH_TOKEN` | worker | opcional: alternativa, token da assinatura Claude (`claude setup-token`); defina só uma das duas |
| `FACTORY_CREDENTIALS_KEY` | worker, CLI, webhook | opcional: chave mestra Fernet que cifra as credenciais guardadas no banco (gere com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). Sem ela só valem as credenciais do ambiente; chave inválida impede o worker de subir |
| `UI_DIST_DIR` | webhook | diretório do `vite build` da UI, servido pelo app privado com fallback para `index.html` (default `frontend/dist`; no Docker, `/app/frontend/dist`). Sem o build, o app privado serve só `/api/*` e `/` dá 404 |
| `FACTORY_API_TOKEN` | webhook | opcional: liga o app privado na `UI_PORT` (`/api/providers`, ver "Provedores de IA", a API de leitura da UI, PER-29, e o login `/api/session`); é o token Bearer e a senha do login da UI; 32+ caracteres (gere com `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Sem ela a `UI_PORT` não sobe (só o app público); token curto impede o servidor de subir |
| `TEMPORAL_UI_URL` | webhook | opcional: base dos links para o Temporal UI na API de leitura da UI; default `http://localhost:8233` |
| `FACTORY_PROVIDER` | worker | **removida**: se ainda estiver definida, o worker não sobe. Escolha o provedor com `software-factory-providers set-config --primary ...` |
| `CODEX_API_KEY` | worker | opcional: auth do Codex via API; defina só uma entre esta e `CODEX_AUTH_FILE` |
| `CODEX_AUTH_FILE` | worker | opcional: auth do Codex pela conta ChatGPT: caminho de uma cópia do `~/.codex/auth.json` (fora do repo; o worker renova o token e grava de volta o que o Codex renovar). No compose, use `/codex/auth.json` (ver "Docker") |
| `CODEX_MODEL` | worker, webhook | modelo padrão do Codex (default `gpt-6.2-sol`) |
| `CLAUDE_MODELS` | worker, CLI, webhook | opcional: modelo do Claude por tipo de sessão, em pares `tipo=modelo` separados por vírgula (ex.: `triage=claude-sonnet-5-5,lens_security=claude-sonnet-5-5`). Tipos: `plan`, `implement`, `analyze`, `fix`, `lens_correctness`, `lens_security`, `triage`, `review_fix`, `resolve_conflicts`. Tipo fora do mapa usa o padrão do Claude Code (sem `--model`, como antes). Tipo desconhecido ou repetido, ou modelo com caractere fora de `A-Z a-z 0-9 . _ : / [ ] -`, impede o worker de subir |
| `CODEX_MODELS` | worker, CLI, webhook | opcional: o mesmo para o Codex; tipo fora do mapa usa `CODEX_MODEL`. Modelo sem preço em `codex_stream.PRICES_USD_PER_MTOK` gera aviso na subida do worker e fica sem custo na tela Usage |
| `GITHUB_APP_ID` | worker | id do GitHub App (ver "GitHub App") |
| `GITHUB_APP_PRIVATE_KEY_PATH` | worker | caminho do arquivo `.pem` com a private key do GitHub App |
| `LINEAR_API_KEY` | worker, webhook | personal API key do Linear, com escrita em issues (muda o status); na `api`, opcional: liga o Up next (leitura) e as ações pela UI (escrita: comentários e status) |
| `SMTP_HOST` | worker | opcional: servidor SMTP do aviso de uso (ex.: `smtp.gmail.com`); sem ele o aviso fica desligado |
| `SMTP_PORT` | worker | porta SMTP com STARTTLS (default `587`) |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | worker | login SMTP (no Gmail, senha de app; exige 2FA); obrigatórias com `SMTP_HOST` |
| `ALERT_EMAIL_FROM` | worker | remetente do aviso (default `SMTP_USERNAME`) |
| `ALERT_EMAIL_TO` | worker | destinatário do aviso; obrigatória com `SMTP_HOST` |
| `ALERT_TIMEZONE` | worker | fuso do horário do reset no email e no aviso de limite no Linear (default `America/Sao_Paulo`) |
| `FACTORY_CONFIRM_SENSITIVE_FILES` | worker | opcional: `true` (default) pergunta no Linear antes do merge de PR com arquivo sensível; `false` faz o merge direto e lista os arquivos no resumo da rodada. Valor inválido impede o worker de subir |
| `FACTORY_SPLIT_MAX_TASKS` | worker | opcional: plano com mais tarefas que isto (default `8`) não segue para a implementação; a factory propõe dividir a issue e espera `dividir` ou `seguir`. `0` desliga. Valor que não é inteiro ≥ 0 impede o worker de subir |
| `FACTORY_SPLIT_MAX_FILES` | worker | opcional: o mesmo para arquivos distintos citados no plano (default `20`). `0` desliga. Valor inválido impede o worker de subir |
| `FACTORY_BUDGET_PLAN_USD` | worker | opcional: custo, em US$, que uma execução do planejamento pode gastar antes de perguntar no Linear (default `1`). `0` desliga |
| `FACTORY_BUDGET_IMPLEMENT_USD` | worker | opcional: o mesmo para a implementação (default `2`). `0` desliga |
| `FACTORY_BUDGET_REVIEW_USD` | worker | opcional: o mesmo para a review (default `5`). `0` desliga |
| `FACTORY_BUDGET_WINDOW_PERCENT` | worker | opcional: % da janela de 5h do provedor que uma etapa pode gastar (default `50`). `0` desliga. Valor fora de 0–100 impede o worker de subir |
| `TOKEN_USAGE_DB` | worker, webhook, CLI | opcional: arquivo SQLite do uso de tokens, da config/credenciais e do limite atual de cada provedor (WAL; o worker grava a execução; a `api` grava a config/credenciais de provedores e a hora do último webhook (`factory_state`); a CLI grava a config; todos precisam apontar para o mesmo arquivo, no mesmo host e volume local) (default `token_usage.db`); no WSL com o repo em `/mnt/c` ou OneDrive, prefira um caminho no lado Linux (ex.: `~/.local/share/software-factory/token_usage.db`): o lock do SQLite em drvfs não é confiável, a sincronização pode travar ou reverter o arquivo, e erro de escrita só vira warning no log |
| `FACTORY_LOG_DIR` | worker, webhook | opcional: diretório dos logs das sessões de IA e dos testes (PER-25; ver "Log das sessões"). Default `session-logs/` ao lado do `TOKEN_USAGE_DB`; precisa estar no mesmo volume que a `api` lê (no compose, `/data/session-logs`). A `api` lê os logs pelo `log_reader`, que recusa caminho fora desse diretório. Sem limpeza automática |

### GitHub App

A fábrica acessa o GitHub como um GitHub App, não com um token pessoal.

1. Crie o App na conta/org dos repos, **sem webhook**, com as permissões **Contents: Read and
   write**, **Pull requests: Read and write** e **Metadata: Read**.
2. Instale o App só nos repos da fábrica: a instalação é a lista de repos permitidos.
3. Gere e baixe a private key (`.pem`) e preencha `GITHUB_APP_ID` e `GITHUB_APP_PRIVATE_KEY_PATH`.

O worker gera, por issue, um token de instalação restrito ao repo dela (validade de 1h, renovado
com 10 min de margem). Ao trocar o `GITHUB_TOKEN` por este App (ou ao mudar assinaturas de
activities), faça o deploy do worker sem nenhum `plan-issue-*`, `implement-issue-*` ou
`review-issue-*` rodando.

### Repo de cada projeto

Não há repo fixo: cada issue diz em qual repo a fábrica trabalha, pelo projeto do Linear em que ela
está.

1. Nos **Resources** do projeto no Linear, adicione um link para o repo do GitHub
   (`https://github.com/<owner>/<repo>`; variantes como `.git`, `/tree/main` ou `www.` também
   valem). O projeto precisa ter links para **exatamente um** repo.
2. Na raiz do repo, na **branch default**, crie um `.factory.toml` com o comando que roda os testes
   no sandbox (exit 0 = verde; a PR só abre com verde):

   ```toml
   test_command = "uv pip install --system -e \".[dev]\" && python -m pytest"
   ```

3. O GitHub App precisa estar instalado nesse repo.

**Dependências entre issues.** Se a issue é bloqueada por outra (relação "blocked by" do Linear)
que ainda não foi concluída, o planejamento não começa: antes de resolver o repo e de mover a
issue, o workflow comenta na issue quais bloqueadores faltam e termina, e a issue fica em `To Do`.
Só o status do tipo `completed` (ex.: `Done`) libera; `Canceled` continua bloqueando. Quando um
bloqueador conclui, o webhook inicia o `UnblockDependentsWorkflow`, que planeja as issues
dependentes em `To Do` com label `Feature`/`Bug` e sem outro bloqueador aberto. A reconciliação
no startup também recupera esse caso. A `LINEAR_API_KEY` precisa enxergar o time das issues
bloqueadoras. Ao fazer deploy dessa mudança, não deixe nenhum `plan-issue-*` rodando.

Um anexo da issue que aponta para `https://github.com/<owner>/<repo>/tree/factory/<...>` (o "pin")
vence o link do projeto; para trocar o repo de uma issue com pin, apague o anexo. Cada workflow
resolve o repo uma vez, no início (o planejamento antes de mover a issue para `In Planning`; a
implementação e a review logo depois de conferir o status). Se não der para resolver (issue sem
projeto, projeto sem link ou com mais de um repo, repo sem acesso ou sem `.factory.toml` válido), o
workflow comenta o motivo na issue e falha. Corrija o link ou o `.factory.toml` e dispare a etapa
de novo: no planejamento, mova a issue para fora de `To Do` e de volta (ou remova e adicione de novo a
label `Feature`/`Bug`); na implementação e na
review, tire a issue do status (`In Progress` / `In Review`) e volte para ele. O `.factory.toml` é
um arquivo sensível na review: PR que o muda só é mergeada com confirmação de uma pessoa (com
`FACTORY_CONFIRM_SENSITIVE_FILES=true`, o default).

### Provedores de IA

O provedor primário (`claude` ou `codex`) e as credenciais ficam no SQLite (`TOKEN_USAGE_DB`),
geridos pela CLI `software-factory-providers` (lê o `.env`; não exige E2B, GitHub nem Linear):

```bash
software-factory-providers show                                    # config e origem das credenciais (nunca os valores)
software-factory-providers set-config --primary codex [--fallback claude] [--failover]
echo "$VALOR" | software-factory-providers set-credential claude --kind api_key   # ou: --kind account
software-factory-providers delete-credential claude
```

O valor da credencial vem por stdin ou prompt, nunca por argumento. `--kind` é `api_key`
(`ANTHROPIC_API_KEY` / `CODEX_API_KEY`) ou `account` (token da assinatura Claude, ou o conteúdo do
`auth.json` da conta ChatGPT). As credenciais ficam cifradas (Fernet) e exigem `FACTORY_CREDENTIALS_KEY`
para gravar e para o worker lê-las. Sem config salva, o primário é `claude`. O worker resolve provedor
e credencial no início de **cada sessão**, então mudar a config vale na sessão seguinte, sem reiniciar.

**Quando o crédito acaba.** Sessão que bate o limite de uso da conta (janela de 5 horas, semanal
ou crédito de API zerado) faz checkpoint e se repete sozinha, sem contar tentativa:

- com `--failover` (e um `--fallback` com credencial), a sessão é refeita na hora no fallback, e as
  seguintes também vão para ele enquanto o limite do primário valer; quando o limite do primário
  passa, a próxima sessão volta para ele;
- sem failover, ou com os dois provedores sem crédito, a issue pausa até o primeiro provedor voltar
  (o menor horário de reset) e posta um aviso no Linear com o horário de retomada;
- sem horário de reset (crédito de API zerado), a pausa não tem fim: tenta de novo a cada 30 min,
  sem perguntar e com um aviso só.

Para parar uma pausa, mova a issue para fora do status da etapa (`In Planning`, `In Progress` ou
`In Review`).

Credencial definida no ambiente (`ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`, `CODEX_API_KEY`,
`CODEX_AUTH_FILE`) vence a do banco para aquele provedor e é somente leitura: `set-credential` e
`delete-credential` recusam. Sessão sem credencial utilizável (nenhuma, chave mestra ausente ou errada)
falha sem retry com `ProviderNotConfigured`, dizendo o que fazer. O worker só avisa no log, sem o
valor, se o primário salvo não tem credencial, e sobe mesmo assim. `FACTORY_PROVIDER` não existe mais:
quem a usava deve removê-la do `.env` e rodar `set-config --primary codex` antes de subir o worker.

**Com Docker**, rode a CLI no container do worker, que usa o banco do compose (`/data/token_usage.db`,
volume `token-data`); `-T` deixa o stdin ser redirecionado:

```bash
docker compose run --rm -T worker software-factory-providers show
docker compose run --rm -T worker software-factory-providers set-credential codex --kind account < ~/.codex/auth.json
```

Rodar a CLI no host grava um `./token_usage.db` diferente, que o worker não lê (e o
`CODEX_AUTH_FILE=/codex/auth.json` do `.env` do compose não vale fora do container).

**API REST.** Com `FACTORY_API_TOKEN` definida, o app privado (`localhost:8001`) expõe as mesmas operações
em `/api/providers`, todas com `Authorization: Bearer $FACTORY_API_TOKEN` (401 sem ele):

| Método e caminho | Corpo | Resposta |
| --- | --- | --- |
| `GET /api/providers` | — | 200 `{config: {primary, fallback, failover}, tasks, connector, providers: [...]}` |
| `PUT /api/providers/config` | `{primary, fallback, failover}` | 200 = corpo do GET; 422 se inválida |
| `PUT /api/providers/{id}/credential` | `{kind: "api_key" \| "account", value}` | 200 = o provedor; 409 credencial do ambiente; 422 inválida; 503 sem `FACTORY_CREDENTIALS_KEY` |
| `DELETE /api/providers/{id}/credential` | — | 204 (também se não existia); 409 credencial do ambiente |
| `POST /api/providers/{id}/test` | — | 200 `{ok, auth_error, error_code, http_status, message, tested_at, account, plan}`; 409 sem credencial |
| `POST /api/providers/{id}/signin` | — | 200 `{signin_id, method, url, expires_at, ...}`; 409 credencial do ambiente; 502 provedor fora ou resposta inesperada (com o status HTTP ou tipo do erro; Codex 404 = device code não habilitado); 503 sem `FACTORY_CREDENTIALS_KEY` |
| `GET /api/providers/{id}/signin/{signin_id}` | — | 200 `{state, message, error, provider?}`; 404 id desconhecido |
| `POST /api/providers/claude/signin/{signin_id}/code` | `{code}` | 200 como o GET; 400 `invalid_code` (continua `pending`); 422 corpo inválido |
| `DELETE /api/providers/{id}/signin/{signin_id}` | — | 204; 404 id desconhecido |

Todo erro de `/api/providers*` (exceto o 401 da autenticação) vem como `{detail, error}`: `detail` é a
mensagem de sempre e `error` um código estável: `unknown_provider` (404), `env_managed` (409),
`master_key_missing` (503; 409 no `POST /test`), `undecryptable` e `no_credential` (409 no
`POST /test`), `invalid_body` (422), `provider_unavailable` (502), `signin_not_found` (404),
`code_not_supported` (404) e `invalid_code` (400, com `detail` = `{state, error, message}`).

```bash
curl -H "Authorization: Bearer $FACTORY_API_TOKEN" localhost:8001/api/providers
```

Cada provedor traz `status` (`connected`, `disconnected`, `expired`, `test_failed`), papel
(`primary`/`fallback`), método e origem da credencial, a máscara (`••••1234`, ou `auth.json` para a
conta ChatGPT; nunca o valor), conta e plano do último teste, a janela de 5h (`utilization` de 0 a 1 e
`resets_at` da última amostra gravada pelas sessões; vazia se a janela já virou), o limite atual
(`provider_limits`) e o último teste. Horários em ISO 8601 UTC. `expired` vem de
duas fontes: um `expires_at` gravado no passado (o token do sign-in do Claude, de cerca de 1 ano; colar
token ou `auth.json` grava sem data) ou um teste recusado (401/403) **da mesma credencial**; trocar a
credencial descarta o resultado antigo. Rede fora ou erro do provedor é `test_failed`.
O teste chama o provedor direto do servidor (leitura leve, sem sandbox) e nunca renova o `auth.json`
do Codex: access token vencido só é anotado, e o worker renova na próxima sessão.

**PER-74 (PR 4): campos prontos para a UI.** O teste de conexão (resposta do `POST /test` e
`last_test` da view) traz `error_code`: `rejected` (o provedor recusou a credencial, 401/403 com JSON,
ou `auth.json` inválido), `network` (rede fora), `blocked` (403 sem JSON, página de bloqueio na frente
do provedor) ou `provider_error` (outro status não 2xx); `null` quando `ok`. `http_status` é o status
HTTP que decidiu o resultado, quando houve. Use o código; `message` é diagnóstico livre.

Cada provedor também traz: `env_var` (só o **nome** da variável quando a credencial vem do ambiente,
ex.: `ANTHROPIC_API_KEY`; nunca o valor), `status_reason` (`credential_expired`, `test_rejected` ou
`test_failed`; `null` quando conectado ou sem credencial), `expired_at` (quando a credencial venceu ou
quando o teste foi recusado), `renewal` (`auto`: conta do Codex, que o worker renova; `expires`: a
credencial tem `expires_at`, como o token do sign-in do Claude; `null` nos outros casos),
`account_display` (conta mascarada, `j•••@gmail.com`), `plan_label` (`Max plan`, `Team plan`) e
`disconnect_impact` (`{code, text}`, o que acontece com as tarefas se a credencial for removida:
`stops_tasks`, `loses_failover` ou `none`; `null` sem credencial ou com credencial do ambiente).

O `GET` (e o `PUT /config`) também traz `tasks` (`{state, active_provider, failover_from, text,
resumes_at}`: onde as tarefas rodam agora, com `state` `primary`, `failover`, `paused` ou `stopped`;
`resumes_at` só em `paused`) e `connector` (`{title, detail, can_toggle}`, o texto entre primário e fallback; `can_toggle` é
`false` quando o outro provedor não está conectado e o failover está desligado: dá para desligar o failover, não para ligar).
Os textos vêm prontos e em inglês. Desconectar o primário **não** passa as tarefas para o fallback:
o failover só cobre limite de uso, e sem credencial as tarefas param (`stopped`).

**Conectar pela API (sign-in).** Sem terminal: a API abre o fluxo, você autoriza no navegador e ela
grava a credencial `account` (substitui até uma `api_key`) e roda o teste de conexão. Precisa de
`FACTORY_CREDENTIALS_KEY` e do provedor sem credencial no ambiente. Os fluxos ficam só na memória da
API (um restart no meio obriga a recomeçar) e expiram em 10 min (Claude) ou 15 min (Codex).

```bash
H="Authorization: Bearer $FACTORY_API_TOKEN"

# Claude: abra `url`, autorize e cole o código `código#state` que a página mostra
curl -X POST -H "$H" localhost:8001/api/providers/claude/signin          # -> signin_id, url
curl -X POST -H "$H" -H 'Content-Type: application/json' -d '{"code": "<código>#<state>"}' \
  localhost:8001/api/providers/claude/signin/<signin_id>/code            # -> {"state": "connected", ...}

# Codex: abra `url`, digite o `user_code` e consulte até conectar (no máximo a cada `interval` s)
curl -X POST -H "$H" localhost:8001/api/providers/codex/signin           # -> signin_id, user_code, url
curl -H "$H" localhost:8001/api/providers/codex/signin/<signin_id>       # pending | connected | denied | expired

curl -X DELETE -H "$H" localhost:8001/api/providers/codex/signin/<signin_id>   # cancelar
```

O estado é `pending`, `connected` (com `provider`: conta e plano), `expired`, `denied` ou `failed`.
O `error` do sign-in diz o motivo: `expired`, `denied`, `provider_error`, `provider_unavailable`
(continua `pending`), `unexpected_response`, `network`, `env_managed`, `master_key_missing` ou
`invalid_credential`; `null` em `pending` normal e em `connected`.
O token do Claude dura cerca de 1 ano e a data aparece em `expires_at`; o do Codex é renovado pelo
worker. Para colar um token ou `auth.json` direto, use `PUT /api/providers/{id}/credential`.

### Ações pela UI

Com `LINEAR_API_KEY` na `api`, o app privado aceita ações que escrevem **só no Linear**; nenhuma sinaliza
o Temporal, e o webhook devolve o reply ao workflow pelo caminho de sempre. `{ref}` é o identifier
(`PER-1`) ou o `issue_id`.

| Rota | Corpo | 200 | Recusas |
|---|---|---|---|
| `POST /api/executions/{ref}/answer` | `{"text": "..."}` (1 a 10000 caracteres após `strip()`) | `{"status": "posted" \| "already_posted", "comment_id"}` | 404 issue; 409 sem pergunta aberta, workflow parado ou pergunta de merge sensível; 422 corpo |
| `POST /api/executions/{ref}/stop` | nenhum | `{"status": "paused" \| "already_paused"}` | 404 issue; 409 sem execução rodando ou status `Paused` inexistente no time |
| `POST /api/executions/{ref}/approve-merge` | `{"sha": "<sha completo>"}` | `{"status": "posted" \| "already_posted", "comment_id", "sha"}` | 404 issue; 409 sem pergunta de merge sensível aberta, workflow parado ou sha diferente do perguntado; 422 corpo |

O reply entra no thread da pergunta aberta mais recente (a de um workflow ainda `running`) com um id
determinístico: repetir a chamada devolve `already_posted` sem comentar de novo. O texto termina com o rodapé
"Enviado pela UI da software-factory.". Sem `LINEAR_API_KEY` ou com o Temporal fora: 503; falha do Linear: 502
(`"Linear: <mensagem>"`).

`stop` move a issue para `Paused` (PER-36): o webhook dispara o `PauseIssueWorkflow`, que para as etapas e comenta
na issue. A branch `factory/<ID>` e a PR ficam; para retomar, volte a issue para `To Do`. O status `Paused`
precisa existir no time (senão 409, sem consultar o Temporal).

```bash
H="Authorization: Bearer $FACTORY_API_TOKEN"
curl -X POST -H "$H" -d '{"text": "use o caminho A"}' localhost:8001/api/executions/PER-1/answer
curl -X POST -H "$H" -d '{"sha": "<sha da pergunta>"}' localhost:8001/api/executions/PER-1/approve-merge
curl -X POST -H "$H" localhost:8001/api/executions/PER-1/stop
```

O túnel ngrok só encaminha a porta `8000` (`/webhooks/linear` e `/health`). Todo `/api/*` vive no app
privado da `UI_PORT` (default `127.0.0.1:8001`), que o túnel não alcança; no app público essas rotas dão 404 (PER-30).

### Login da UI

A UI abre em `http://127.0.0.1:${UI_PORT}/` (default `http://127.0.0.1:8001/`), servida pelo app privado a partir do build em `UI_DIST_DIR`.

A UI autentica pelo app privado. `POST /api/session` com `{"token": "<FACTORY_API_TOKEN>"}` grava o cookie
`factory_session` (`HttpOnly`, `SameSite=Strict`, `Path=/`, 30 dias; sem `Secure`, porque o app privado é
HTTP local). `GET /api/session` diz se a sessão é válida e `DELETE /api/session` a encerra. Nas ações
(`POST`, `PUT`, `PATCH`, `DELETE`) autenticadas por cookie, o cabeçalho `X-Factory-UI: 1` é obrigatório (sem
ele, 403); com Bearer não precisa. Trocar o `FACTORY_API_TOKEN` derruba todas as sessões. O navegador ignora a porta ao enviar cookies, então o
`factory_session` vai para todo serviço em `localhost` (o Temporal UI na :8233, por exemplo, também o recebe).

### UI web

SPA React + Vite em `frontend/`, servida como estático pelo app privado.

```bash
# dev: Vite em http://localhost:5173, com proxy de /api para 127.0.0.1:8001
# (o backend precisa estar no ar com FACTORY_API_TOKEN)
cd frontend && npm install && npm run dev

# build: gera frontend/dist, servido pelo app privado em http://127.0.0.1:8001/
cd frontend && npm run build

# testes (Vitest + Testing Library)
cd frontend && npm test
```

Login: sem cookie, a casca abre com um aviso pedindo o token; cole o `FACTORY_API_TOKEN` no campo e a UI
passa a carregar os dados. No Docker, o build do front roda no primeiro estágio do `Dockerfile`.

A página `/components` (fora da sidebar) mostra os componentes base da UI e os de pipeline (progresso das etapas, linha de estado, stepper, bloco de estado e metadados, nos seis estados) com dados de exemplo.

### Aviso de uso da sessão

Com `CLAUDE_CODE_OAUTH_TOKEN` e `SMTP_HOST` configurados, o worker lê os eventos `rate_limit_event`
que o Claude Code emite no stream-json de toda sessão (planejamento, implementação, análise, correção
e review). Quando a janela de 5 horas da assinatura passa de 80%, ele manda um email com o percentual
e o horário em que o limite reseta. Sai um email por janela, mesmo com várias sessões em paralelo:
o `UsageAlertWorkflow` tem id `usage-alert-five-hour-<resetsAt>` e o Temporal recusa o segundo.
Com o Codex como provedor e uma credencial de conta ChatGPT (`CODEX_AUTH_FILE` ou a do banco), vale o mesmo para a janela de 5 horas
do Codex, com id `usage-alert-codex-five-hour-<resets_at>`, mas o worker só lê o uso no **fim** da
sessão (do rollout do Codex), então o email sai depois dela, não durante. Com `CODEX_API_KEY` não há
sessão e o aviso não dispara.
Limitações: com `ANTHROPIC_API_KEY` não há sessão e o aviso não dispara; a saída do comando de
testes não é monitorada; um retry do envio depois de um SMTP que deu certo pode duplicar o email.

### Relatório de tokens

Toda sessão de IA (Claude ou Codex, menos `run_tests`) grava no SQLite (`TOKEN_USAGE_DB`) os tokens de input,
output, cache write e cache read, o custo estimado e o modelo. No fim do planejamento, da implementação
e da review o worker cria ou edita **um comentário por issue** no Linear com os totais por etapa; no
merge (issue em `Done`) o comentário ganha a linha `Total:`. Workflow que falha não publica, mas os
registros entram no próximo comentário; falha ao publicar só gera um warning.

Cada registro guarda o `provider` (coluna adicionada no schema v2; bancos antigos são migrados no
primeiro uso, e o comentário rotula "(Codex)" e "% da sessão do Codex"). Com `CLAUDE_CODE_OAUTH_TOKEN`
(ou `CODEX_AUTH_FILE`) o relatório também mostra a parcela da janela de 5 horas usada pela sessão
(`max(last) - min(first)` por `resetsAt`). É uma estimativa: inclui outro uso da mesma conta no intervalo
e tem granularidade de 1%. Sem o evento `result` do stream, os tokens vêm da soma das mensagens
`assistant` (subconta output) e o registro aparece como `(parcial)`. O arquivo assume um único worker.

```bash
# sessões que rodaram no fallback por limite do primário (PER-41)
sqlite3 token_usage.db "SELECT issue_id, stage, provider, failover_from FROM sessions WHERE failover_from IS NOT NULL"
# tokens e custo por etapa, por issue
sqlite3 token_usage.db "SELECT issue_id, stage, COUNT(*) sessoes,
  SUM(input_tokens+output_tokens+cache_creation_tokens+cache_read_tokens) total,
  SUM(cost_usd) custo FROM sessions GROUP BY issue_id, stage"
# média de tokens por 1% da janela de 5h (com assinatura); aproximada: sessão que cruza duas janelas conta nos
# dois grupos e sessões sem amostras da janela ficam de fora
sqlite3 token_usage.db "SELECT AVG(t / (s*100)) FROM (SELECT SUM(input_tokens+output_tokens+cache_creation_tokens+cache_read_tokens) t,
  MAX(w.util_last)-MIN(w.util_first) s FROM sessions JOIN session_windows w ON w.session_key = sessions.key
  GROUP BY sessions.issue_id, sessions.stage, w.resets_at HAVING s > 0)"
# limite atual de cada provedor (motivo five_hour/seven_day/api_credit/unknown; resets_at vazio = até
# uma sessão terminar sem limite)
sqlite3 token_usage.db "SELECT * FROM provider_limits"
```

### Log das sessões

Toda sessão de IA (todos os tipos, Claude e Codex) e toda execução de `run_tests` grava, enquanto roda,
um log legível em `FACTORY_LOG_DIR/<AAAA-MM-DD, UTC>/<key>.jsonl`, onde `<key>` é a mesma `key` da
tabela `sessions` (nos testes, a `key` de `test_runs`). Cada linha é um JSON
`{"ts": "<ISO 8601 UTC com ms>", "level": "INFO|WARN|ERROR|RUN", "text": "..."}`; o texto tem no máximo 500
caracteres. Ao lado fica o `<key>.raw.jsonl` com o stdout bruto da sessão (o teste não tem bruto: a saída é o
próprio log; só as primeiras 3000 linhas e as últimas 1000 são guardadas). No fim os arquivos viram `.jsonl.gz`.
O que o log cobre e o caminho vão para o SQLite (`TOKEN_USAGE_DB`): `session_logs` (status, `log_path`,
`raw_path`, skills usadas e arquivos escritos) e `test_runs` (comando, status, `exit_code`, resumo da falha e o
`log_path`; a saída fica no arquivo do `log_path`, não no banco). Com o log desligado (`log_dir` vazio, só nos
testes unitários) nenhuma das duas tabelas ganha linha.

O `.jsonl` pode ser lido enquanto a sessão roda (`orchestration/log_reader.py`, PER-28): a leitura parte de
um offset em bytes e devolve só as linhas completas, junto com o próximo offset. Quando a sessão acaba e o
arquivo vira `.jsonl.gz`, o mesmo offset continua valendo, porque o gzip guarda os mesmos bytes.

**Redação:** toda linha e todo bruto passam pela redação antes de ir para o disco: valores das credenciais do
provedor no sandbox (só os segredos: o `CODEX_HOME` é caminho e fica legível), tokens (GitHub, Anthropic, Linear, E2B, JWT), URLs com credencial e valores de chaves
JSON sensíveis (também na forma escapada do bruto, ex. `\"refresh_token\": \"...\"`) viram `[redigido]`. O
texto é redigido antes do corte de 500 caracteres, então um segredo no limite não sobra pela metade. Gravar o log nunca derruba a sessão: se o diretório não for gravável, a
sessão termina normalmente e o log é desligado com um warning.

```bash
sqlite3 token_usage.db "SELECT session_key, session_kind, status, log_path FROM session_logs WHERE issue_id = 'PER-25'"
zcat <log_path> | jq -r '"\(.ts) \(.level) \(.text)"'
```

Não há limpeza automática: os logs antigos ficam no disco até alguém apagá-los.

### Eventos da execução

O que pede atenção humana vai para a tabela `events` do `TOKEN_USAGE_DB` (PER-18): perguntas (`question`, com
`reason`, `comment_id` e `expires_at`), respostas (`answer`), falhas (`failure`), paradas (`stopped`, inclusive
pausa e cancelamento) e merges (`merged`). Uma pergunta fica aberta (`closed_at IS NULL`) até ser respondida
ou até a execução falhar, parar ou fazer merge. Gravar o evento nunca derruba o workflow.

```bash
sqlite3 token_usage.db "SELECT created_at, reason, text FROM events WHERE kind = 'question' AND closed_at IS NULL"
```

### KPIs de consumo

Desde a PER-45 cada sessão grava também o **tipo** (`session_kind`: `plan`, `implement`, `analyze`,
`fix`, `lens_correctness`, `lens_security`, `triage`, `review_fix`, `resolve_conflicts`) e a
**rodada** (`round`): a rodada da review para lentes, triagem e `review_fix`, o número da tentativa
para `analyze` e `fix`, e vazio para as demais. Registros de antes disso ficam com os dois campos
vazios e aparecem como `desconhecido`. A review concluída grava as decisões dos achados da rodada
(`review_rounds`) e o merge feito pela fábrica fica em `issue_merges`.

```bash
software-factory-kpis                          # lê TOKEN_USAGE_DB (ou ./token_usage.db)
software-factory-kpis --db caminho.db --since 2026-12-01
docker compose run --rm -T worker software-factory-kpis   # banco do compose
```

Por issue: custo (soma dos `cost_usd` conhecidos; Codex sem custo mostra `-`), se foi mergeada pela
fábrica, número de rodadas de review concluídas, se foi aprovada na 1ª rodada (a 1ª rodada mais
antiga sem achado `fix` nem `ask`; `-` sem review) e a % de achados `reject` sobre todos os achados.
O resumo traz custo por issue mergeada, rodadas por issue e taxa de aprovação na 1ª rodada (só entre
issues com review) e % de reject; depois vem o custo por tipo de sessão. `--since AAAA-MM-DD` mantém
só as issues cuja **primeira** sessão é dessa data em diante, para comparar lotes antes e depois de
uma mudança. Banco inexistente sai com erro (código 1) sem criar arquivo.

### Backfill dos metadados das issues

Desde a PER-26 os workflows gravam projeto, issue e PR nas tabelas `projects` e `issues` do
`TOKEN_USAGE_DB`. Issues que já tinham sessões ou eventos antes disso ficam sem linha; rode o backfill
**uma vez depois do deploy** para buscá-las no Linear (exige `LINEAR_API_KEY`):

```bash
software-factory-backfill
docker compose run --rm -T worker software-factory-backfill   # banco do compose
```

Imprime `gravadas: N, não encontradas: N, falhas: N` e sai com código 1 se alguma issue falhar; rodar de
novo só processa as que faltam. Repo e branch das issues antigas ficam vazios até o próximo run delas.

## Worker (Temporal + E2B)

```bash
software-factory-worker
```

Para cada issue aceita pelo webhook, o `PlanIssueWorkflow` (id `plan-issue-<issue id>`):

1. resolve o repo da issue (sem repo, comenta o motivo na issue e falha sem mover a issue);
   se `factory/<ID>` já tem PR aberta ou plano (retomada depois de uma pausa), move a issue de
   `To Do` para `In Review` ou `In Progress` e para por aqui; PR já mergeada só vira comentário;
2. move a issue de `To Do` para `In Planning` no Linear (se ela não estiver em `To Do`, não move
   e segue planejando);
3. cria um sandbox E2B (template `claude`);
4. clona o repo da issue (ver [Repo de cada projeto](#repo-de-cada-projeto)) em `/home/user/repo`,
   sem deixar o token no `origin`;
5. roda `claude -p` com a skill `writing-plans` (superpowers, vendorizada) para escrever o plano em
   `docs/superpowers/plans/<IDENTIFIER>.md` — o Claude só pode ler o repo e escrever esse arquivo;
6. commita o plano e faz push na branch `factory/<IDENTIFIER>`;
7. destrói o sandbox (sempre, inclusive em falha);
8. move a issue para `In Progress`.

**Issue grande (PER-50):** se o plano passa de `FACTORY_SPLIT_MAX_TASKS` tarefas ou
`FACTORY_SPLIT_MAX_FILES` arquivos distintos (defaults 8 e 20), o passo 8 espera: a factory comenta
uma proposta de divisão em partes (a do planejador, ou um agrupamento das tarefas) e aguarda o
reply. `dividir` cria uma sub-issue por parte (em Backlog, com projeto e labels da mãe), liga cada
uma à seguinte com `blocks` e move todas para `To Do`, onde a primeira é planejada e as outras
esperam a anterior; a issue original fica em `In Planning` com o plano completo na branch. `seguir`
move a issue para `In Progress` e implementa o plano inteiro. O time precisa de um status do tipo
Backlog.

Os status `To Do`, `In Planning` e `In Progress` precisam existir no time da issue (o nome é
comparado sem diferenciar maiúsculas). Em falha a issue fica no status em que estava, normalmente
`In Planning`. A API do Linear é só GraphQL (`https://api.linear.app/graphql`), chamada com `httpx`.

O plano e a branch ficam no resultado do workflow, na UI do Temporal (http://localhost:8233).

Quando a issue entra em `In Progress` (movida pelo `PlanIssueWorkflow` ou por uma pessoa), o
`ImplementIssueWorkflow` (id `implement-issue-<issue id>`):

1. confere que a issue segue em `In Progress` (senão encerra sem fazer nada) e que os status
   `In Review` e `In Planning` existem no time, e depois resolve o repo da issue;
2. checa pela API do GitHub se o plano existe em `factory/<IDENTIFIER>`; se não existe, move a
   issue de volta para `In Planning` e encerra, sem criar sandbox;
3. cria um sandbox E2B e clona a branch `factory/<IDENTIFIER>` (últimos 50 commits) — o `origin` fica sem o token
   (o Claude roda com `Bash` liberado; isso dificulta, mas não impede, que ele chegue ao token,
   já que o push depois roda no mesmo sandbox);
4. roda `claude -p` para implementar o plano (até 30 min, sem retry), com
   `--permission-mode bypassPermissions` para poder editar `.claude/` (as sessões que escrevem
   código rodam assim; planejamento, análise de falha e lentes da review mantêm a lista restrita de
   ferramentas);
5. roda o `test_command` do `.factory.toml` no repo (o orquestrador não confia no relato do Claude); estourar o timeout
   de 10 min conta como vermelho;
6. com verde, commita o que faltar e faz push na branch (o token só entra no ambiente desse
   comando; commit e push rodam com os hooks do repo desligados); o sandbox é destruído (sempre, inclusive em falha);
7. abre o PR `factory/<IDENTIFIER>` → branch default pela API REST do GitHub (reaproveita um PR
   já aberto) e move a issue para `In Review`.

Com testes vermelhos, o workflow entra no **loop de correção**: faz push de um checkpoint
`wip: tentativa <n> de <IDENTIFIER> (testes vermelhos)` na branch (a PR só abre com verde) e repete,
cada passo em seu próprio sandbox, analisar a falha (skill `systematic-debugging`, vendorizada),
planejar e corrigir, até os testes ficarem verdes. Uma sessão de análise ou de correção que falha
(erro ou timeout do Claude) não encerra o loop: vira mais uma tentativa vermelha. Se o Claude tiver uma dúvida que só uma pessoa
resolve, ou depois de 5 correções seguidas sem verde, o workflow posta uma pergunta como
comentário na issue e espera; **responda com um reply na thread desse comentário** (sem resposta em
7 dias o workflow falha). Para parar o loop, mova a issue para fora de `In Progress` (o status é
conferido antes de cada tentativa e a cada hora durante a espera); nesse caso termina sem PR.
Qualquer outra falha (sandbox, clone, push, a implementação inicial) deixa a issue em `In Progress`.

Uma sessão **bloqueada** também vira pergunta: quando o Claude Code nega uma ferramenta
(`permission_denials` do stream-json, mesmo com testes verdes) ou quando a correção termina sem mudar
nenhum arquivo e os testes seguem vermelhos. O que a sessão mudou fica num checkpoint `wip` e o
comentário diz a etapa, a ferramenta, o arquivo e como destravar: mude o que for preciso e responda
(a fábrica roda **uma** nova sessão; se ela parar no mesmo ponto, pergunta de novo), ou mova a issue
para fora do status e de volta para recomeçar.

Quando a issue entra em `In Review` (movida pelo `ImplementIssueWorkflow` ou por uma pessoa), o
`ReviewIssueWorkflow` (id `review-issue-<issue id>`) revisa a PR `factory/<IDENTIFIER>`:

1. cria um sandbox e roda primeiro o `test_command` no head clonado; vermelho (checkpoint `wip`,
   push de uma pessoa...) entra no loop de correção, conta rodada e a review recomeça, então nada
   vermelho é revisado nem mergeado;
2. com os testes verdes, roda **em paralelo** duas lentes só de leitura sobre a PR:
   `correctness` (skill `requesting-code-review`) e `security`. A partir da segunda rodada a review
   olha só o delta desde o sha revisado, com os achados em aberto, e a lente de security só roda se o
   delta tocar superfície de risco ou houver achado de security em aberto; `important` novo vira
   follow-up em vez de bloquear. As lentes confirmam cada achado
   no código e gravam um relatório JSON com a evidência. A triagem aplica as regras em código
   (`minor` vira `note`; achado que já foi `fix` ou `issue` em rodada anterior herda a decisão) e
   só chama uma sessão **sem ferramentas** quando sobra achado ambíguo; ela decide `fix`, `issue`,
   `reject` ou `ask` a partir do prompt, sem reler o repo. A skill `receiving-code-review` fica só
   na correção da review;
3. achado `minor` vira sempre `note`, então o loop converge;
4. `issue` cria uma issue de follow-up no Linear **sem** label de gatilho (a pessoa adiciona
   `Feature`/`Bug` se quiser que a fábrica pegue), sem repetir a mesma issue entre rodadas;
5. cada rodada posta um comentário de resumo na issue;
6. com `fix`, uma sessão de correção roda os testes, faz push e começa nova rodada;
7. sem `fix`, faz o merge **squash** da PR usando o sha revisado, **sem humano**, e move a issue
   para `Done` (se o head mudou desde a review, revisa de novo, e isso conta rodada). A branch
   `factory/<IDENTIFIER>` não é apagada.

**Arquivos sensíveis:** se o diff da PR muda `CLAUDE.md` ou `AGENTS.md` (em qualquer diretório), qualquer coisa sob `.claude/`, `.github/workflows/`, `pytest.ini`, `tox.ini`, `setup.cfg`, `pyproject.toml`, `conftest.py`, `.pre-commit-config.yaml`, `Makefile` e `.factory.toml`, o merge só acontece depois de uma pessoa
confirmar com um reply na pergunta que o workflow posta (uma vez por sha revisado). A lista é
calculada pelo orquestrador com `git diff --name-only --no-renames` (mover um arquivo sensível
também conta), antes de qualquer Claude, porque esses arquivos podem mudar o comportamento do próprio
revisor, da CI ou dos testes. Com `FACTORY_CONFIRM_SENSITIVE_FILES=false` no worker, a review aprovada
e verde faz o merge sem perguntar e lista os arquivos sensíveis no comentário de resumo da rodada; os
testes antes da review, a validação do sha no merge e a nova review quando o head muda continuam
valendo. A opção vem só do ambiente do worker (nunca do repo), fica gravada no `RepoTarget` de cada
execução e só vale para execuções iniciadas depois do restart: para aplicar a uma review em andamento,
tire a issue de `In Review` e volte.

Depois de 3 rodadas (`MAX_REVIEW_ROUNDS`) sem merge (correção, review que falhou, testes
vermelhos antes da review ou head que mudou antes do merge), ou se a PR não puder ser mergeada
(conflito, branch protection), o workflow pergunta no Linear (**reply na thread**, 7 dias). Para
parar, mova a issue para fora de `In Review`.

Requisitos e ressalvas da review:

- O time do Linear precisa do status `Done`.
- O GitHub App precisa poder fazer merge: **Contents** e **Pull requests: Read and write**
  (mais **Metadata: Read**), que já são necessários.
- Branch protection que exige aprovação **bloqueia o merge**: o autor da PR é o bot do GitHub App
  e a regra continua valendo para ele. Nesse caso o workflow pergunta; aprove ou ajuste a regra.
- Sugestão: ative "Automatically delete head branches" no repo alvo, já que a fábrica não apaga
  `factory/<IDENTIFIER>`.
- Ainda não validado em sandbox E2B real: os dois processos `claude` das lentes rodam ao mesmo
  tempo e compartilham `~/.claude`; e os perfis sem ferramentas da triagem (`--tools ""` no
  Claude, `--disable shell_tool` no Codex).

## Executar (servidor de webhooks)

```bash
software-factory          # lê .env; sobe o público em HOST:PORT (default 0.0.0.0:8000) e, com FACTORY_API_TOKEN, o privado em UI_HOST:UI_PORT (default 127.0.0.1:8001)
# ou, só o app público (webhook e /health; sem /api/* nem UI):
uvicorn software_factory.api:create_app --factory --env-file .env --reload
```

Endpoints:

- `GET /health` → `{"status": "ok"}`
- `POST /webhooks/linear` → recebe webhooks do Linear

## Webhook do Linear

O Linear exige uma URL HTTPS pública. Localmente, exponha a porta com um túnel:

```bash
ngrok http --url=<seu-dominio>.ngrok-free.app 8000
# ou
cloudflared tunnel --url http://localhost:8000
```

No Linear: **Settings → API → Webhooks → New webhook**

- URL: `https://<túnel>/webhooks/linear`
- Resource types: **Issues** e **Comments** (os replies às perguntas do loop chegam como
  comentários)
- Copie o *signing secret* para `LINEAR_WEBHOOK_SECRET` no `.env`

O endpoint valida a assinatura (`Linear-Signature`, 401 se inválida) e o
`webhookTimestamp` (400 se tiver mais de 60s). Com label `Feature`/`Bug`, issues cujo status
**mudou para `To Do`**, ou **criadas** ou **atualizadas** recebendo uma dessas labels fora de um status
do tipo Backlog/Triage, iniciam o planejamento (issue criada em Backlog espera até entrar em `To Do`), e issues cujo status
**mudou para `In Progress`** iniciam a implementação e para **`In Review`** iniciam a review (se o mesmo evento adiciona a label e muda
o status, vale só o planejamento). Status do tipo `canceled` inicia o cancelamento e `Paused`,
a pausa (nessa ordem, antes de tudo). Issue que muda para um status `completed` inicia o desbloqueio dos dependentes (sem exigir label). Comentários criados como **reply** numa thread viram o signal `human_answer` do workflow de
planejamento, implementação ou review da issue (`accepted`, ou `ignored` se não houver um rodando). Os demais eventos
retornam 200 `{"status": "ignored"}`.
Issues aceitas iniciam o workflow (`{"status": "accepted"}`, ou `"duplicate"` se já houver um
rodando para a issue);
se o Temporal estiver indisponível, responde 503 para o Linear reenviar.

## Reconciliação no startup

Eventos que chegam com o servidor de webhooks fora se perdem. Por isso, ao subir, o servidor
inicia o `ReconcileIssuesWorkflow` (id `reconcile-issues`). Ele roda no worker, busca no Linear
as issues com label `Feature`/`Bug` e inicia a etapa que cada uma espera pelo status:

| Status | Etapa | Momento do gatilho |
| --- | --- | --- |
| `To Do` | planejamento | o mais recente entre a criação, a adição de uma label de gatilho, a entrada em `To Do` e a conclusão de um bloqueador |
| `In Progress` | implementação | a última entrada da issue no status |
| `In Review` | review | a última entrada da issue no status |

O workflow só é iniciado se nenhum run dele (`plan-issue-<id>`, `implement-issue-<id>`,
`review-issue-<id>`) começou depois do gatilho, com 2 min de folga para diferença de relógio.
O desbloqueio de dependentes (conclusão de um bloqueador) compara com o `completedAt` exato do bloqueador, sem essa folga.
Um run que falhou depois do gatilho conta como feito, como no webhook: reiniciar o servidor não
refaz uma implementação que falhou. Um run ainda em execução também é pulado. Falha ao iniciar a
reconciliação vai para o log e o servidor sobe mesmo assim.

Limitações:

- Uma label adicionada fora de `To Do` com o servidor fora não é recuperada, e `In Planning` não
  é varrido (é onde um planejamento que falhou deixa a issue).
- A checagem usa o histórico do Temporal, que só guarda runs fechados durante a retenção do
  namespace (24h no servidor de dev). Gatilho mais antigo que a retenção é **pulado**, com um
  aviso no log do worker: não dá para saber se já rodou, e reexecutar uma implementação ou uma
  review que falhou custa caro (a review pode até fazer merge). Aumente a retenção (seção
  Temporal) para cobrir paradas mais longas.
- Com o servidor de dev em memória (sem `--db-filename`), reiniciar o Temporal apaga o histórico
  dentro da retenção também, e uma issue cujo run falhou volta a rodar.
- A varredura pega as issues de **todos os times** que a `LINEAR_API_KEY` enxerga, como um
  webhook configurado para todos os times. Se o webhook é de um time só, use uma chave (ou um
  workspace) que só enxergue esse time.

## Testes

```bash
# Suíte inteira em paralelo: um processo por núcleo (-j N para mudar), cada um com seu
# servidor de teste do Temporal; mostra a saída só dos processos que falharam.
PYTHONPATH=src python3 -m tests.parallel

# Sequencial, ou um módulo só
PYTHONPATH=src python3 -m unittest discover -s tests
PYTHONPATH=src python3 -m unittest tests.test_<modulo>
```
