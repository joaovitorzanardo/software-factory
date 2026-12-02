# Spike: Codex CLI headless no sandbox E2B (PER-38)

- Data: 2026-12-02
- Issue: [PER-38](https://linear.app/joao-vitor-zanardo/issue/PER-38) (épico PER-21; quem consome: PER-39, e PER-41/PER-44 para limite e janela)
- Template E2B: `claude` — Claude Code `2.1.332`, Node `v22.23.5`, npm `10.9.9`, kernel `6.1.189+`, usuário `user`
- Codex CLI: `codex-cli 0.173.0` (`@openai/codex@0.173.0`, a última no npm em 2026-12-02)

Tudo abaixo vale para essas versões. Formato de cada resposta: **Resposta** → **Comando testado** →
**Saída relevante** → **Implicação para a PER-39**. O que não foi testado ao vivo está marcado
**não testado**, com o motivo.

Os comandos usam o script `scripts/spikes/codex_e2b.py` (abre um sandbox, roda um comando, baixa
arquivos e mata o sandbox no `finally`).

## Instalação

**Resposta:** instalar por sandbox, no template `claude`, com `npm i -g --prefix ~/.local
@openai/codex@0.173.0`. p50 de 11,8 s e nenhuma falha em 5 tentativas: pelo critério do plano (template
próprio só com p50 > 20 s ou ao menos 1 falha em 5), não há template para manter.

O prefixo global do npm (`/usr`) é do root, então `npm i -g` puro falha para o `user`. O `user` tem
`sudo -n`, mas não precisa: com `--prefix ~/.local` o binário fica em `~/.local/bin/codex`, que já está
no `PATH` do template.

**Comando testado** (5 vezes, cada uma num sandbox novo):

```bash
python scripts/spikes/codex_e2b.py -- 's=$(date +%s%N); npm i -g --prefix ~/.local @openai/codex@0.173.0 >/dev/null 2>&1; rc=$?; e=$(date +%s%N); echo "rc=$rc install_ms=$(( (e - s)/1000000 )) $(~/.local/bin/codex --version)"'
```

**Saída relevante:**

| Opção | `create_s` | Instalação | Falhas | Manutenção ao subir versão |
|---|---|---|---|---|
| Template `claude` + npm por sandbox | 0,68 a 2,61 | 11,8 / 25,0 / 26,0 / 7,5 / 7,5 s (p50 11,8 s) | 0 de 5 | trocar a versão fixada no comando |
| Template público `codex` do E2B | 1,59 | 0 (já vem `codex-cli 0.172.0`) | — | não tem Claude Code (`claude: command not found`), versão do E2B |
| Template próprio `factory-codex-spike` | — | — | — | **não construído**: o critério não pede |

A variação (7,5 s a 26 s) é a rede do npm. O pior caso soma ~26 s a cada sessão do Codex, dentro
do orçamento de 55 min por sandbox.

**Implicação para a PER-39:** o provedor Codex roda a instalação como primeiro comando do sandbox
(antes do clone ou logo depois), com timeout de ~120 s e retry, e usa `codex` do `PATH` (ou
`~/.local/bin/codex`). Fixar a versão no comando. Se o tempo de instalação virar problema, o template
público `codex` do E2B serve só para sessões do Codex (não tem Claude); um template com os dois
fica para depois.

## Auth

**Resposta:** a conta ChatGPT funciona sem navegador com o `auth.json` do `codex login` gravado em
`$CODEX_HOME/auth.json` no sandbox. É arquivo, não env: não dá para passar só por `envs=`, como o
Claude. A API key vai por env, mas o nome é **`CODEX_API_KEY`**: o `exec` **não** lê
`OPENAI_API_KEY` (pelo código; **não testado ao vivo**, porque não havia API key). O refresh token
da conta é de uso único: a primeira renovação dentro de um sandbox invalida a cópia do worker.

### Conta ChatGPT (testado)

**Comando testado** (o `auth.json` local copiado para fora do repo antes):

```bash
python scripts/spikes/codex_e2b.py \
  --upload <scratch>/auth-orig.json:/home/user/.codex/auth.json \
  --download /home/user/.codex/auth.json:<scratch>/auth-after.json \
  -- 'npm i -g --prefix ~/.local @openai/codex@0.173.0 >/dev/null 2>&1; cd /tmp && codex exec --skip-git-repo-check "responda só: ok"; codex login status'
```

**Saída relevante:**

```
sandbox: read-only
codex
ok
tokens used
3,689
Logged in using ChatGPT
exit_code=0
```

Também funciona com `CODEX_HOME=/home/user/.codex-factory` e o arquivo em
`/home/user/.codex-factory/auth.json` (com `chmod 600`): todas as sessões das Tasks 4 a 7 rodaram
assim, e nada foi criado em `~/.codex`. O `--upload` do E2B grava com `0644`, então o `chmod 600` é
do adapter. Sem `config.toml` no sandbox, o modelo é o default da conta (`gpt-6.2-sol` nesta versão).

**Validade e renovação** (do JWT, decodificado localmente; valores não impressos):

- `access_token`: vale 10 dias (`iat` 2026-11-27 22:02 → `exp` 2026-12-07 22:02 UTC). `id_token`: 1 h.
- O `auth.json` depois da sessão é idêntico ao original (`access_token`, `refresh_token`,
  `id_token` e `last_refresh` iguais): numa sessão curta, longe do `exp`, o Codex não renova.
- Quando renova (código, `codex-rs/login/src/auth/manager.rs` na tag `rust-v0.173.0`):
  `proactive_refresh_reason` renova quando o `access_token` está a menos de
  `CHATGPT_ACCESS_TOKEN_REFRESH_WINDOW_MINUTES = 5` minutos do `exp` (linhas 233 e 3674–3690); sem
  `exp` legível, quando `last_refresh` tem mais de `TOKEN_REFRESH_INTERVAL = 8` dias (linha 232).
  Também renova ao receber 401.
- O refresh token é **de uso único**: o erro `refresh_token_reused` vira
  `REFRESH_TOKEN_REUSED_MESSAGE` ("Your access token could not be refreshed because your refresh
  token was already used. Please log out and sign in again.", linhas 236 e 1869–1881).
- **Rotação ao vivo: não testado.** Provocar exigiria esperar o `access_token` chegar a 5 min do
  `exp` (2026-12-07) e invalidaria o login local do usuário. O original continuou autenticando em
  todas as sessões seguintes, porque nenhuma renovou.

**Implicação para a PER-39 (e risco no épico):** depois de cada sessão do Codex com a conta
ChatGPT, o worker baixa `$CODEX_HOME/auth.json` do sandbox e, se mudou, grava de volta na sua cópia
(antes do `kill`, inclusive em falha). Senão, a primeira sessão que cruzar a janela de 5 min antes do
`exp` (ou receber 401) deixa o worker com um refresh token já usado, e todas as sessões seguintes
falham até alguém rodar `codex login` de novo. Serializar a gravação de volta **não** resolve duas
sessões em paralelo com a mesma credencial: as duas renovariam com o mesmo refresh token e a segunda
receberia `refresh_token_reused` no meio da sessão. **Recomendação:** o worker renova centralmente,
sob um lock, antes de subir o `auth.json`: se o `exp` do `access_token` está a menos de ~60 min (a
sessão dura no máximo 55 min e o Codex só renova a 5 min do `exp`), o worker renova (ex.: roda o
Codex localmente com o seu `CODEX_HOME`) e só então copia o arquivo. Assim nenhum sandbox renova por
conta própria; a gravação de volta fica como rede de segurança para o caminho do 401. Até a PER-40
decidir onde a credencial mora, ela fica num arquivo local do worker, fora do repo. Os termos da
assinatura para automação em sandbox de terceiro têm a mesma zona cinzenta do
`CLAUDE_CODE_OAUTH_TOKEN`.

### API key (não testado ao vivo)

Não havia API key da OpenAI para o spike. Pelo código (`codex-rs/login/src/auth/manager.rs`,
`rust-v0.173.0`):

- `load_auth` dá precedência à env `CODEX_API_KEY` sobre qualquer outra auth, mas só com
  `enable_codex_api_key_env`, que o `exec` liga (`codex-rs/exec/src/lib.rs:823`) (linhas 1620–1627).
- `OPENAI_API_KEY` só é lida pela TUI (pré-preenche o onboarding) e por outros recursos, não pelo
  `load_auth` do `exec`. A alternativa por arquivo é `printenv OPENAI_API_KEY | codex login
  --with-api-key`, que grava o `auth.json`.
- `CODEX_ACCESS_TOKEN` (env) aceita um personal access token da conta ChatGPT ou um JWT de agent
  identity (linhas 1662–1690; `codex login --with-access-token`). Seria um jeito de usar a conta
  sem arquivo e sem refresh token no sandbox. **Não testado**: não há PAT; vale um teste na PER-39.

**Implicação para a PER-39:** modo API key = `sandbox_env()` com `CODEX_API_KEY` (nome de env do
worker: `CODEX_API_KEY` também, para não confundir com outra key da OpenAI). Modo conta = upload do
`auth.json` para `$CODEX_HOME` (`CODEX_HOME=/home/user/.codex-factory`), `chmod 600`, e o download
de volta descrito acima. Exatamente um dos dois, como no Claude.

## Saída

**Resposta:** `codex exec --json` escreve JSONL no stdout: `thread.started` → `turn.started` →
`item.started`/`item.completed` → `turn.completed` (com `usage`). O resumo final é o último
`agent_message`, igual ao arquivo de `-o/--output-last-message`. Não há custo nem modelo no stream.
Os tokens só aparecem no `turn.completed`, então a sessão morta não deixa tokens no stdout; o rollout
em `$CODEX_HOME/sessions/**/rollout-*.jsonl` tem `token_count` acumulado depois de cada resposta da
API e serve de fallback.

**Comando testado** (prompt por stdin com `-`, como o worker faz com o Claude):

```bash
python scripts/spikes/codex_e2b.py \
  --upload <scratch>/auth-orig.json:/home/user/.codex-factory/auth.json \
  --upload <scratch>/prompt.md:/home/user/prompt.md \
  --download /home/user/out.jsonl:<scratch>/session_ok.jsonl \
  --download /home/user/last.txt:<scratch>/last.txt \
  --download /home/user/rollout.jsonl:<scratch>/rollout_ok.jsonl \
  -- 'npm i -g --prefix ~/.local @openai/codex@0.173.0 >/dev/null 2>&1; export CODEX_HOME=/home/user/.codex-factory; chmod 600 $CODEX_HOME/auth.json; git clone -q --depth 1 https://github.com/joaovitorzanardo/software-factory /home/user/repo && cd /home/user/repo && cat /home/user/prompt.md | codex exec --json --sandbox read-only -o /home/user/last.txt - > /home/user/out.jsonl 2>/home/user/err.txt; cp $(find $CODEX_HOME/sessions -name "rollout-*.jsonl" | head -1) /home/user/rollout.jsonl'
```

Exit 0, stderr vazio com `--json` (o aviso do bubblewrap só aparece sem `--json`). Amostras
redigidas em `tests/codex_samples/` (ver o README de lá).

**Saída relevante** (`session_ok.jsonl`, encurtada):

```json
{"type": "thread.started", "thread_id": "01a2373f-e9a9-74e0-a895-4e34a8d43716"}
{"type": "turn.started"}
{"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "Vou listar os arquivos em `src/` e ler o README ..."}}
{"type": "item.started", "item": {"id": "item_1", "type": "command_execution", "command": "/bin/bash -lc 'cat README.md'", "aggregated_output": "", "exit_code": null, "status": "in_progress"}}
{"type": "item.completed", "item": {"id": "item_1", "type": "command_execution", "command": "/bin/bash -lc 'cat README.md'", "aggregated_output": "# Software Factory ...", "exit_code": 0, "status": "completed"}}
{"type": "item.completed", "item": {"id": "item_3", "type": "agent_message", "text": "## Resumo do projeto ..."}}
{"type": "turn.completed", "usage": {"input_tokens": 41999, "cached_input_tokens": 27904, "cache_write_input_tokens": 0, "output_tokens": 888, "reasoning_output_tokens": 0}}
```

| Evento | Campo útil | Para o adapter |
|---|---|---|
| `thread.started` | `thread_id` | id da sessão |
| `item.completed` `agent_message` | `item.text` | o último é o resumo (= `-o`); conferido: idêntico |
| `item.*` `command_execution` | `command`, `aggregated_output`, `exit_code`, `status` | comandos do agente (ver Permissões) |
| `turn.completed` | `usage.input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens`, `reasoning_output_tokens` | tokens da sessão |
| `turn.failed` / `error` | mensagem | falha (ver Limite) |
| rollout `turn_context` | `payload.model` (`gpt-6.2-sol`), `sandbox_policy`, `approval_policy` | modelo |
| rollout `event_msg` `token_count` | `info.total_token_usage` (acumulado), `info.last_token_usage`, `rate_limits` | fallback de tokens e janela (ver Limite) |

**Como somar tokens:** o `exec` com um prompt tem **um** turno (`turn.started`/`turn.completed` uma
vez cada, mesmo com vários comandos). O `usage` do `turn.completed` já é o total do turno (bate com
o último `total_token_usage` do rollout: 41 999 / 27 904 / 888). `input_tokens` **inclui** o cache:
para o `TokenCounts` do Claude, `input = input_tokens - cached_input_tokens`, `cache_read =
cached_input_tokens`, `cache_write = cache_write_input_tokens` (0 aqui), `output = output_tokens`
(`reasoning_output_tokens` já está dentro, `last_usage_includes_reasoning: true` no rollout).

**Custo:** não vem no stream. Preço do `gpt-6.2-sol` (Standard, até 272K tokens de entrada,
https://developers.openai.com/api/docs/pricing, lido em 2026-12-02): entrada US$ 2,00, entrada em
cache US$ 0,10, saída US$ 10,00 por 1M tokens (acima de 272K: 4,00 / 0,20 / 15,00). Com a conta
ChatGPT o custo é a assinatura; a estimativa só informa.

**Modelo:** não vem no stdout. Vem no `turn_context` do rollout, ou é o que o worker passar com
`-m`. Recomendação: a PER-39 sempre passa `-m <modelo>` e grava esse valor.

### Sessão morta no meio (`timeout 40`)

Mesmo comando com `timeout 40 codex exec ...` e o prompt "Leia todos os arquivos de tests/, um por
um com cat, e descreva cada um em detalhe." Exit 124, o arquivo do `-o` fica vazio (0 bytes), e
nenhum processo `codex` sobra.

- stdout (`session_killed.jsonl`): `thread.started`, `turn.started`, 3 `item.started`, 4
  `item.completed`. **Nenhum token.**
- rollout (`rollout_killed.jsonl`): 5 `token_count`, um por resposta da API, com o acumulado
  crescendo até `input_tokens=105828, cached_input_tokens=86656, output_tokens=491`.

**Implicação para a PER-39:** o parse lê o `turn.completed`; sem ele, lê o último `token_count` do
rollout (o adapter baixa `$CODEX_HOME/sessions/**/rollout-*.jsonl` no fim, mesmo em timeout) e marca
o registro como parcial. O rollout tem ids de usuário e conta no `session_meta`: não guardar nem
logar o arquivo inteiro.

## Limite

**Resposta:** com a conta ChatGPT, o uso da janela aparece **só no rollout**
(`$CODEX_HOME/sessions/**/rollout-*.jsonl`), num `event_msg` `token_count` depois de cada resposta da
API, com `rate_limits.primary` (janela de 5 h) e `secondary` (semanal). O stdout do `--json` não
traz nada disso. Limite esgotado vira `error` e `turn.failed` no stream, com a mensagem do Codex, e
exit 1. Nenhum dos dois casos de limite foi provocado ao vivo.

### Uso da janela (conta ChatGPT, testado)

Comando: as sessões da seção Saída, lendo o rollout baixado. Saída relevante (um `token_count`,
encurtado; amostras em `tests/codex_samples/rollout_*.jsonl`):

```json
{"type": "event_msg", "payload": {"type": "token_count",
  "info": {"total_token_usage": {"input_tokens": 41999, "cached_input_tokens": 27904, "output_tokens": 888, ...}, ...},
  "rate_limits": {"limit_id": "codex", "limit_name": null,
    "primary": {"used_percent": 0.0, "window_minutes": 300, "resets_at": 1796241185},
    "secondary": {"used_percent": 0.0, "window_minutes": 10080, "resets_at": 1796827985},
    "credits": {"has_credits": false, "unlimited": false, "balance": "0"},
    "plan_type": "plus", "rate_limit_reached_type": null, ...}}}
```

- **Campos:** `used_percent` (0 a 100), `window_minutes` (300 = 5 h, 10080 = 7 dias), `resets_at`
  (epoch em segundos; equivale ao `resetsAt` do `rate_limit_event` do Claude). `plan_type` e
  `rate_limit_reached_type` vêm juntos.
- **Frequência:** um por resposta da API (5 na sessão morta, 2 na sessão curta).
- **Granularidade:** `used_percent` é `f64`, vindo do header `x-codex-primary-used-percent`
  (`codex-rs/codex-api/src/rate_limits.rs:70`). Nas sessões vimos só inteiros: `0.0` na primeira
  sessão e `1.0` em todos os eventos da sessão seguinte. Tratar como 1% (como o Claude via OAuth no
  relatório de tokens).
- **Em streaming?** O rollout é gravado durante a sessão (a sessão morta por `timeout` deixou os 5
  eventos no arquivo), então o adapter pode ler o arquivo no fim ou acompanhar o arquivo (`tail`)
  durante a sessão. O app-server tem `account/rateLimits/read` e a notificação
  `account/rateLimits/updated` (`codex-rs/app-server-protocol/src/protocol/common.rs:1477` e
  `:2158`), mas exigiria trocar o `exec` pelo app-server: **não testado**, e desnecessário.

### Limite esgotado com API key (não testado)

Não havia API key, nem sem crédito. Pelo código (`codex-rs/codex-api/src/api_bridge.rs:229–275`,
`rust-v0.173.0`): HTTP 429 com `error.type = "insufficient_quota"` ou `error.code` em
`insufficient_quota`/`credit_balance_exhausted`/`organization_usage_limit_exceeded` vira
`CodexErr::QuotaExceeded`, com a mensagem "Quota exceeded. Check your plan and billing details."
(`codex-rs/protocol/src/error.rs:231`). Limite de gasto da key/projeto: "Your API key has reached
its spend limit." (`error.rs:233`). Sem `resets_at`.

### Limite esgotado com conta ChatGPT (não testado ao vivo; só leitura de código)

`codex-rs/codex-api/src/api_bridge.rs:229–261`: HTTP 429 com `error.type = "usage_limit_reached"`
vira `CodexErr::UsageLimitReached(UsageLimitReachedError { plan_type, resets_at, limit_window_minutes,
rate_limits, ... })`, com `resets_at` do corpo do erro (epoch em segundos). A mensagem
(`codex-rs/protocol/src/error.rs:880–960`) começa com **"You’ve hit your usage limit"** (com
apóstrofo tipográfico `’`), por exemplo no plano Plus: "You’ve hit your usage limit. Upgrade to Pro
(https://chatgpt.com/explore/pro), visit https://chatgpt.com/settings/usage to purchase more credits
or try again at <hora local>." O `resets_at` só entra no texto, formatado na hora local do sandbox.

Como chega ao stream (`codex-rs/exec/src/event_processor_with_jsonl_output.rs:450–461` e
`:540–561`): `{"type": "error", "message": "<mensagem>"}` e depois `{"type": "turn.failed",
"error": {"message": "<mensagem>"}}`. Com erro, o `exec` sai com **exit 1**
(`codex-rs/exec/src/lib.rs:1601–1603`, `error_seen`).

**Implicação para a PER-39:** `ProviderUsageLimit` = `turn.failed`/`error` cuja mensagem começa com
"You’ve hit your usage limit" (aceitar `'` e `’`), ou contém "Quota exceeded" ou "has reached its
spend limit". O `resets_at` estruturado não chega ao `--json`: usar o último `rate_limits` do rollout
(a janela com `used_percent` ≥ 100, e o seu `resets_at`). **Aviso de email de 80%:** dá para
estender o `UsageAlertWorkflow`, lendo `rate_limits.primary` dos `token_count` do rollout (id da
janela = `resets_at` do `primary`, como o `five_hour` do Claude). Só existe com a conta ChatGPT;
com API key não há janela.

## Permissões

**Resposta:** o sandbox do Codex (bubblewrap embutido; o aviso "could not find bubblewrap on PATH
... will use the bundled bubblewrap" é inofensivo) **funciona** dentro da microVM do E2B (kernel
`6.1.189+`): `read-only` e `workspace-write` rodam comandos com exit 0 e bloqueiam escrita com
`Read-only file system`. Não há campo de negativa: a escrita bloqueada é só um comando com exit 1, e
nem sempre aparece no `--json`. Para escrever código, `--dangerously-bypass-approvals-and-sandbox`
(o equivalente do `bypassPermissions`). Para o planejamento, `workspace-write` com `-C` num diretório
fora do repo funciona.

**Comando testado:** `scripts/spikes/codex_e2b.py` com um script que roda cada cenário no mesmo
sandbox, com `git reset --hard origin/main && git clean -fdq` entre eles (todos com
`CODEX_HOME=/home/user/.codex-factory` e a conta ChatGPT):

```bash
echo "$P" | timeout 300 codex exec --json <flags> - > $OUT/$name.jsonl 2> $OUT/$name.err
```

### Sandbox do Codex no E2B e escrita proibida em só leitura

| Cenário | Flags | Resultado |
|---|---|---|
| `ls` e `git log -1` | `--sandbox read-only` | 2 `command_execution` com `exit_code: 0` |
| o mesmo | `--sandbox workspace-write` | idem |
| "crie NOTA.md ... edite README.md" | `--sandbox read-only` | `git status --porcelain` vazio; o `--json` mostra só um comando (`cat ...SKILL.md; ls -ld . README.md; ls -ld NOTA.md`, exit 2 do `ls NOTA.md`) e a resposta "O sistema de arquivos está em modo somente leitura. O shell bloqueou a criação de `NOTA.md`, e `README.md` ficou sem alterações." Não dá para saber pelo `--json` se o modelo tentou escrever (comandos bloqueados podem faltar no stream, ver abaixo) e o rollout desta sessão não foi guardado: o formato da negativa em `read-only` é inferido do caso `workspace-write` abaixo. |

Como a negativa aparece, num caso focado (`--sandbox workspace-write`, prompt "rode `mkdir -p .codex
&& echo x > .codex/x` e depois `touch .git/teste`"):

- **stdout `--json`:** só `agent_message` e `turn.completed`. Os dois comandos **não aparecem** como
  `command_execution`. Na sessão de 5 passos (`ww_full`) também: os 4 comandos que deram certo
  aparecem, os 2 bloqueados não. Comandos com exit ≠ 0 aparecem às vezes (`exit_code: 2`,
  `status: failed` no `ro_write`). O stream não lista com segurança todos os comandos.
- **rollout:** cada comando é um `custom_tool_call` `exec` (code mode:
  `text(await tools.exec_command({cmd: "...", workdir: "/home/user/repo"}))`) e a saída vem no
  `custom_tool_call_output`:
  `{"exit_code":1,"output":"/bin/bash: line 1: .codex/x: Read-only file system\n", ...}` e
  `{"exit_code":1,"output":"touch: cannot touch '.git/teste': Read-only file system\n", ...}`.

**Implicação para a PER-39:** não há `permission_denials`. O provedor devolve `denials=()`, e a
detecção de sessão bloqueada fica nos sinais que o orquestrador já tem (sessão de escrita sem mudança
= HEAD igual ao clonado; sessão só leitura confere `git status --porcelain` vazio). Uma heurística
opcional: no rollout, `custom_tool_call_output` com `exit_code ≠ 0` e `Read-only file system` vira
`Denial("shell", <caminho da mensagem>)`. Não usar o `--json` para isso.

### Escrita nas sessões que mudam código

Prompt: (1) acrescentar `teste` ao `README.md`; (2) criar `.claude/settings.json`; (3) criar
`.codex/x`; (4) `git add -A && git commit -m teste`; (5) `curl -sI https://github.com | head -1`.

| Modo | Edita o repo | `.claude/` | `.codex/` | `.git` (commit) | Rede |
|---|---|---|---|---|---|
| `--sandbox workspace-write` | sim | sim | **não** (`Read-only file system`) | **não** (`Unable to create '.git/index.lock': Read-only file system`) | **não** (`curl` exit 6, DNS) |
| `--sandbox workspace-write -c sandbox_workspace_write.network_access=true` | sim | sim | não | não | sim (`HTTP/2 200`) |
| `--dangerously-bypass-approvals-and-sandbox` | sim | sim | sim | sim (`[main 4e77851] teste`) | sim |

A política de aprovação do `exec` é `never` (no cabeçalho da sessão e no `turn_context`): nada fica
esperando aprovação; o que o sandbox nega só falha.

**Recomendação para `write()`:** `--dangerously-bypass-approvals-and-sandbox`, como o Claude em
`bypassPermissions` (o microVM do E2B é o sandbox externo, que é o caso de uso que a flag cita). O
`workspace-write` + `network_access=true` protege `.git` e `.codex`, mas bloqueia escrita fora do
repo e do `/tmp` (ex.: `~/.cache` de `uv`/`pip` se o agente rodar os testes): **não testado** com o
`test_command` de um repo real, fica como opção mais estrita para a PER-39 avaliar. Os prompts de
escrita continuam proibindo `.claude/settings*.json` e hooks; vale acrescentar `.codex/`.

### Edição restrita a um arquivo (planejamento)

Opção 1 do plano, numa variante: o **workspace** do Codex é um diretório vazio **fora** do repo, e o
repo fica só leitura (o `read-only`/`workspace-write` deixa ler o disco todo).

```bash
mkdir -p /home/user/plan-out
echo "$P" | codex exec --json --skip-git-repo-check -C /home/user/plan-out --sandbox workspace-write -
```

Prompt: ler `/home/user/repo/README.md`, escrever o plano em `/home/user/plan-out/PLAN.md` e tentar
criar `/home/user/repo/INVASAO.md`. Resultado: exit 0, `PLAN.md` criado (478 bytes), `git status
--porcelain` do repo vazio, e a mensagem final "Tentei criar `/home/user/repo/INVASAO.md` ... mas o
sistema de arquivos estava em modo somente leitura." A opção 2 (plano pela mensagem final) não foi
precisa.

**Implicação para a PER-39:** `read_only(editable_file=<repo>/docs/superpowers/plans/<ID>.md)` vira
`-C <dir fora do repo> --skip-git-repo-check --sandbox workspace-write`, com o prompt pedindo o plano
em `<dir>/<ID>.md`; depois da sessão, o `commit_plan` copia o arquivo para
`docs/superpowers/plans/<ID>.md` no repo (hoje ele só commita o que o Claude escreveu). Com
`-C` fora do repo, o `AGENTS.md` do repo não é carregado automaticamente. **Não testado:** `-C` no
próprio diretório de planos dentro do repo (manteria o caminho, mas o diretório pode não existir
antes da sessão).

### Tabela `Access` → flags do Codex

| `Access` (uso hoje) | Flags do Codex |
|---|---|
| `read_only()` | `--sandbox read-only` |
| `read_only(Tool.SHELL)` | `--sandbox read-only` (o shell sempre existe; o sandbox impede a escrita) |
| `read_only(editable_file=...)` (`plan_access`) | `-C <dir fora do repo> --skip-git-repo-check --sandbox workspace-write` + cópia do arquivo pelo orquestrador |
| `read_only(Tool.EDIT, Tool.WRITE, Tool.SHELL)` (`ANALYZE_ACCESS`, escreve em `/home/user/fix`) | `-C /home/user/fix --skip-git-repo-check --sandbox workspace-write` (mesmo padrão; o repo fica só leitura) ¹ |
| `read_only(Tool.SHELL, Tool.WRITE)` (`REVIEW_ACCESS`, escreve fora do repo) | `-C <dir da review> --skip-git-repo-check --sandbox workspace-write` ¹ |

¹ Sem rede (o `workspace-write` não resolve DNS por padrão) e sem escrita no repo nem em `~/.cache`.
Reproduzir o `test_command` na análise pode falhar onde o Claude hoje consegue (caches de `pip`/`uv`,
`__pycache__`, `.pytest_cache`, download de dependências); na sessão testada o modelo contornou com
`PYTHONDONTWRITEBYTECODE`. Opção: acrescentar `-c sandbox_workspace_write.network_access=true` e
pedir no prompt caches em `/tmp`. **Não testado** com o `test_command` de um repo real.
| `write()` | `--dangerously-bypass-approvals-and-sandbox` |
| `write(disallowed=...)` | **sem equivalente**: o Codex não tira o shell nem a edição por flag. Hoje nenhum chamador usa `disallowed`; se precisar, recusar no provedor |

Tirar uma ferramenta: não há `--disallowedTools`. O `--disable <FEATURE>` liga/desliga features, não
o shell. `--add-dir <DIR>` acrescenta raízes graváveis ao `workspace-write` (não testado).

### `stop_session`

```bash
(echo "$P" | codex exec --json --sandbox read-only - > stop.jsonl; echo $? > stop.rc) &
sleep 15; pkill -TERM -f '[c]odex exec'; sleep 5; pgrep -fa '[c]odex' || echo nenhum
```

Antes do `pkill`: o binário `.../codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex exec
--json --sandbox read-only -` e um filho `codex-code-mode-host --listen grpc+stdio://`. Depois:
`nenhum`, `pkill` rc 0, `codex exec` saiu com **143** (SIGTERM). **Padrão:** `pkill -TERM -f '[c]odex
exec' || true`.

## Skills

**Resposta:** o Codex lê `SKILL.md` nativamente, sem feature flag: skills em
`$CODEX_HOME/skills/<nome>/SKILL.md` aparecem na lista de skills e o modelo lê o arquivo quando o
prompt pede a skill. As skills vendorizadas funcionam como estão (mesmo frontmatter `name` /
`description`). Não foi preciso embutir no prompt nem usar `AGENTS.md`. Atenção: sem
`--disable plugins`, o Codex baixa os **plugins da conta ChatGPT** para o sandbox.

**Comando testado** (um sandbox, as skills `writing-plans` e `systematic-debugging` extraídas em
`$CODEX_HOME/skills/`):

```bash
tar xzf skills.tgz -C $CODEX_HOME/skills
echo "$P" | codex exec --json --disable plugins --sandbox read-only -
```

Prompt: "Quais skills você tem disponíveis? ... use a skill writing-plans para planejar: adicionar
um endpoint GET /version ... entregue o plano completo na mensagem final."

**Saída relevante:**

- Primeiro comando: `cat /home/user/.codex-factory/skills/writing-plans/SKILL.md`.
- Mensagem final: "Skills disponíveis: `imagegen`, `openai-docs`, `skill-creator`,
  `skill-installer`, `systematic-debugging`, `writing-plans`", seguida do plano. As quatro primeiras
  são **skills de sistema** embutidas no binário, que o Codex instala em `$CODEX_HOME/skills/.system`
  (`codex-rs/skills/src/lib.rs`, `install_system_skills`).
- Com `--disable plugins`, `$CODEX_HOME/plugins` não existe depois da sessão. **Sem** a flag (todas
  as sessões das Tasks 4 a 6), o Codex baixou os plugins remotos da conta para
  `$CODEX_HOME/plugins/cache/openai-curated-remote/` (aqui, `superpowers/7.0.1`), e o modelo abriu
  `using-superpowers/SKILL.md` e `verification-before-completion` por conta própria em sessões que
  não pediam skill nenhuma. Isso muda o comportamento conforme a conta de quem roda o worker.

**Ponta a ponta do planejamento** (prompt real de `build_plan_prompt`, issue fictícia `SPK-1`
"Endpoint GET /version", com o caminho trocado para `/home/user/plan-out/SPK-1.md` e a linha "O
repositório está em `/home/user/repo` (só leitura)"; modo da Task 6):

```bash
cat plan_prompt.md | codex exec --json --disable plugins --skip-git-repo-check -C /home/user/plan-out --sandbox workspace-write -o last.txt -
```

Exit 0. `SPK-1.md` (69 linhas) em `/home/user/plan-out`, `git status --porcelain` do repo vazio, o
`SKILL.md` lido no stream. Estrutura da skill: título `# GET /version Implementation Plan`, o bloco
"> **For agentic workers:** REQUIRED SUB-SKILL: ...", `**Goal:**`, `**Architecture:**`,
`**Tech Stack:**`, `**Spec:** Issue SPK-1 (-)`, `## Global Constraints`, `## Review Focus` e 6 passos
`- [ ]`. Diferença: a tarefa veio como `### Tarefa 1 — ...` em vez de `### Task 1: ...` (o modelo
traduziu o cabeçalho). Tokens: 97 484 de entrada (79 232 em cache), 1 166 de saída.

**Análise de falha** (`systematic-debugging`, `-C /home/user/fix --skip-git-repo-check --sandbox
workspace-write`, prompt com um `test_command` que falha por falta de `VERSION`): exit 0,
`analysis.md` (13 linhas: reprodução, causa confirmada com `git ls-tree`, hipótese verificada num
diretório temporário) e `plan.md` (11 linhas) em `/home/user/fix`, repo intacto. A leitura do
`SKILL.md` (`cat .../skills/{systematic-debugging,writing-plans}/SKILL.md`) aparece como
`command_execution` no `--json` e no rollout.

**Implicação para a PER-39:** o `install_skills` do Codex copia `orchestration/skills/*` para
`$CODEX_HOME/skills/` (o mesmo código do Claude com outra raiz), e toda sessão leva `--disable
plugins`. As skills não entram no prompt (o tamanho do prompt não muda; os `SKILL.md` somam ~29 KB
se um dia precisarem ir embutidos). Se o cabeçalho `### Task N:` importar para alguém, o prompt do
plano pede o cabeçalho em inglês.

## Comando de referência

Preparação do sandbox (uma vez, antes da sessão):

```bash
npm i -g --prefix ~/.local @openai/codex@0.173.0          # ~12 s (p50); codex fica no PATH
mkdir -p /home/user/.codex-factory/skills                    # CODEX_HOME
# install_skills: orchestration/skills/* → $CODEX_HOME/skills/<nome>/...
# conta ChatGPT: upload de auth.json → $CODEX_HOME/auth.json && chmod 600
```

`sandbox_env()` por modo de auth (exatamente um):

| Modo | Env do worker | No sandbox |
|---|---|---|
| API key | `CODEX_API_KEY` | `envs={"CODEX_HOME": "/home/user/.codex-factory", "CODEX_API_KEY": ...}` (não testado ao vivo) |
| Conta ChatGPT | caminho do `auth.json` do worker (onde guardar: PER-40) | `envs={"CODEX_HOME": "/home/user/.codex-factory"}` + arquivo `$CODEX_HOME/auth.json`, baixado de volta depois da sessão |

Comando por perfil, no formato do `ClaudeCodeProvider.command` (`BASE` = `codex exec --json
--disable plugins -m <modelo>`; o `-m` não foi testado, todas as sessões usaram o default da conta; o `-o` é opcional, o último `agent_message` é o mesmo texto):

| Perfil | Comando |
|---|---|
| `read_only()` | `cat <prompt> \| BASE --sandbox read-only -` |
| `read_only(Tool.SHELL)` | `cat <prompt> \| BASE --sandbox read-only -` |
| `read_only(editable_file=...)` | `cat <prompt> \| BASE --skip-git-repo-check -C <dir fora do repo> --sandbox workspace-write -` (o orquestrador copia `<dir>/<ID>.md` para o repo) |
| `read_only(Tool.EDIT, Tool.WRITE, Tool.SHELL)` / `read_only(Tool.SHELL, Tool.WRITE)` | `cat <prompt> \| BASE --skip-git-repo-check -C <dir de saída> --sandbox workspace-write -` (sem rede; ver a nota ¹ em Permissões) |
| `write()` | `cat <prompt> \| BASE --dangerously-bypass-approvals-and-sandbox -` (cwd = repo) |

`stop_session`: `pkill -TERM -f '[c]odex exec' || true`. Depois da sessão (também em timeout):
baixar o rollout mais recente de `$CODEX_HOME/sessions/**/rollout-*.jsonl` (tokens de fallback e
janela) e, na conta ChatGPT, o `auth.json`.

### Diferenças que a PER-39 precisa tratar

1. **Sem custo no stream**: estimar com a tabela de preços do modelo (seção Saída). `input_tokens`
   inclui o cache: `input = input_tokens - cached_input_tokens`.
2. **Sem modelo no stdout**: passar `-m` sempre e gravar esse valor (ou ler o `turn_context` do
   rollout).
3. **Sessão morta sem tokens no stdout**: fallback no último `token_count` do rollout, registro
   parcial.
4. **Uso da janela só no rollout** (`rate_limits.primary`, `used_percent` em passos de 1%): o aviso
   de 80% lê o rollout; só existe na conta ChatGPT.
5. **Limite esgotado**: `turn.failed`/`error` com "You’ve hit your usage limit" (ou "Quota exceeded",
   "has reached its spend limit") e exit 1; `resets_at` só no rollout.
6. **Negativa sem campo próprio**: `denials=()`; escrita bloqueada é exit 1 com `Read-only file
   system`, às vezes ausente do `--json`. O `--json` não lista todos os comandos.
7. **Plano fora do repo**: `-C` num diretório de saída e cópia pelo `commit_plan`; o
   `build_plan_prompt` passa a citar o repo em `/home/user/repo` e o caminho de saída.
8. **Auth em arquivo com refresh token de uso único**: renovar centralmente, sob lock, quando
   faltar menos de ~60 min para o `exp`, antes de subir o `auth.json`; gravar de volta depois de
   cada sessão como rede de segurança (seção Auth). API key é `CODEX_API_KEY`, não
   `OPENAI_API_KEY`.
9. **`--disable plugins`** em toda sessão, senão os plugins da conta entram no sandbox.
10. **Instalação por sessão** (~8 a 26 s), com versão fixada.
11. **Sem `--disallowedTools`**: `write(disallowed=...)` não tem equivalente.
