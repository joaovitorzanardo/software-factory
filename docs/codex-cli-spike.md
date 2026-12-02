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
falham até alguém rodar `codex login` de novo. Duas sessões em paralelo com a mesma credencial
podem renovar juntas e uma delas perde: o worker precisa serializar a gravação (e, até a PER-40
decidir onde a credencial mora, guardar num arquivo local do worker, fora do repo). Os termos da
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

## Limite

## Permissões

## Skills

## Comando de referência
