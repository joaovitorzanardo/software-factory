# Spike: Codex CLI headless no sandbox E2B — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Descobrir, com comandos testados num sandbox E2B real, como rodar o Codex CLI sem interação no lugar do `claude -p`, e registrar as respostas numa nota que a PER-39 implementa sem precisar experimentar de novo.

**Architecture:** Nenhum código de produção. Um script de experimento (`scripts/spikes/codex_e2b.py`) abre um sandbox, roda um comando com as envs pedidas, mede o tempo, baixa arquivos e mata o sandbox no `finally`. Cada task responde uma pergunta da issue e escreve a sua seção em `docs/codex-cli-spike.md`. As saídas `--json` reais (redigidas) ficam em `tests/codex_samples/`, para virar fixture dos testes do adapter da PER-39. No fim, a nota é ligada na PER-38 e a decisão do template vai para o épico PER-21.

**Tech Stack:** Python 3.12, `e2b` (`AsyncSandbox`, e o SDK de template do E2B se a Task 2 precisar), Codex CLI (`@openai/codex`, npm), `jq`.

**Spec:** Issue PER-38 (https://linear.app/joao-vitor-zanardo/issue/PER-38), parte do épico PER-21 (prepara R2). Quem consome o resultado: PER-39 (provedor Codex) e, para limite/janela, PER-41/PER-44.

## Decisões tomadas neste plano (não estão na spec)

- **Nota em `docs/codex-cli-spike.md`** (versionada, em pt-BR), com um comentário na PER-38 apontando para ela e um resumo. O comentário sozinho se perde. A seção "Resultado do spike" do plano de tokens (`2026-11-18-token-usage-report.md`) é o modelo de tom: fatos medidos, com números e o comando.
- **Cada resposta da nota segue o formato**: *Resposta* (1 a 3 linhas) → *Comando testado* (bloco) → *Saída relevante* (encurtada) → *Implicação para a PER-39*. Hipótese não confirmada fica marcada como **não testado**, com o motivo.
- **Versão fixa**: anote `codex --version` e a versão do template `claude` (`claude --version`) no topo da nota. Tudo vale para essa versão. As flags citadas abaixo são **hipóteses** baseadas na documentação até meados de 2026. O primeiro passo de cada task confere a flag no `--help` da versão instalada, e a nota usa o nome real.
- **Template de teste** (se a Task 2 construir um): nome `factory-codex-spike`, apagado ou renomeado na PER-39. O template definitivo é da PER-39.
- **Critério da decisão de template** (Task 2): template próprio se a instalação por sandbox levar **p50 > 20 s** ou **falhar em pelo menos 1 de 5** tentativas. Senão, instalação por sandbox (sem template para manter). Se o usuário preferir outro corte, ele vale.
- **Fixtures redigidas**: antes do commit, `rg` por `sk-`, `eyJ` (JWT), `refresh_token`, `account_id` e email nas amostras. Nada de `auth.json` no repo, nem parcial.
- **Branch** `feat/per-38-codex-spike`, criada a partir de `feat/per-37-ai-provider` (a PER-39 constrói em cima das duas).

## Global Constraints

- Sem código em `src/`. Sem mudança no CLAUDE.md (a PER-39 atualiza stack e invocação). Nenhuma dependência nova no `pyproject.toml`.
- Sandbox sempre morto no `finally`. Plano Hobby do E2B: nada passa de ~1h por sandbox.
- Segredos (`OPENAI_API_KEY`, `auth.json` da conta ChatGPT, `E2B_API_KEY`) só no `.env`/ambiente local e em `envs=` do sandbox. Nunca em comando impresso, nota, fixture ou commit.
- Rodar como o usuário padrão do sandbox (`user`, não root), como o worker roda o Claude.
- Repo de teste para as sessões: um clone pequeno e público (ex.: o próprio `software-factory` na branch `main`), em `/home/user/repo`, o mesmo caminho do worker.
- Nota e comentários em português.

## Review Focus

1. **Sandbox do Codex dentro do E2B**: o `--sandbox read-only`/`workspace-write` do Codex usa Landlock/seccomp no Linux. Se o kernel da microVM do E2B não suportar, todo comando de shell falha e a sessão "só leitura" não funciona. Esperado: a Task 6 testa isso primeiro e, se falhar, a nota registra o mapeamento alternativo (ex.: bypass + `git status --porcelain` vazio conferido pelo orquestrador nas sessões de leitura).
2. **Rotação do refresh token da conta ChatGPT**: se o Codex renovar o token dentro do sandbox e o servidor invalidar o refresh token antigo, o `auth.json` do worker para de funcionar depois da primeira sessão longa. Esperado: a Task 3 confere se o `auth.json` muda durante a sessão e se o original ainda autentica depois.
3. **Sessão sem evento final** (timeout, `pkill`): os tokens já gastos precisam aparecer em algum evento anterior, como o fallback do `TokenMeter`. Esperado: a Task 4 mata uma sessão no meio e registra o que sobra no stream.
4. **Limite esgotado**: dá para provocar só com API key sem crédito. A janela de 5h da conta ChatGPT não dá para esgotar de propósito. Esperado: a Task 5 captura o erro real da API key e, para a conta, cita o trecho do código-fonte do Codex (arquivo e linha, na tag da versão testada) com o texto e o evento do erro.
5. **Pedido de escrita numa sessão só leitura**: o Claude devolve `permission_denials`. O Codex pode só falhar o comando em silêncio. Esperado: a Task 6 pede uma escrita proibida e registra o que aparece no stream (item, exit code, mensagem), para a PER-39 mapear em `Denial` ou declarar que não há negativa.

---

### Task 1: Script de experimento e nota vazia

**Files:**
- Create: `scripts/spikes/codex_e2b.py`
- Create: `docs/codex-cli-spike.md`

**Interfaces:**
- Produces: CLI `python scripts/spikes/codex_e2b.py [--template NOME] [--env NOME ...] [--upload LOCAL:REMOTO ...] [--download REMOTO:LOCAL ...] [--timeout S] -- '<comando shell>'`. Lê o `.env` (`python-dotenv`, já dependência do projeto) só para `E2B_API_KEY` e para as envs pedidas em `--env`. Roda o comando com `sandbox.commands.run(cmd, envs=..., timeout=...)` (usuário padrão), imprime stdout, stderr e exit code, e em stderr as linhas `create_s=<s>` e `run_s=<s>`. Baixa os arquivos pedidos depois do comando, mesmo com exit ≠ 0. `sandbox.kill()` no `finally`. Default de `--template`: `claude`.

- [ ] **Step 1: Escrever o script** conforme a interface acima. Use `AsyncSandbox.create(template=..., timeout=...)`, como `create_sandbox` em `orchestration/activities.py`. Sem testes unitários (é ferramenta de spike).

- [ ] **Step 2: Conferir**

Run: `PYTHONPATH=src .venv/bin/python scripts/spikes/codex_e2b.py -- 'whoami; node --version; npm --version; claude --version; uname -r'`
Expected: `user`, versões impressas, `create_s=` e `run_s=` em stderr, e o sandbox some do `e2b sandbox list` depois.

- [ ] **Step 3: Criar `docs/codex-cli-spike.md`** com o cabeçalho (data, versões do Codex, do Claude e do kernel do Step 2, link da PER-38) e uma seção vazia por pergunta: Instalação, Auth, Saída, Limite, Permissões, Skills, mais "Comando de referência" (preenchida na Task 8).

- [ ] **Step 4: Commit**

```bash
git add scripts/spikes/codex_e2b.py docs/codex-cli-spike.md
git commit -m "docs: script e nota do spike do Codex CLI (PER-38)"
```

### Task 2: Instalação — template próprio ou instalação por sandbox

- [ ] **Step 1: Medir a instalação no template `claude`, 5 vezes, cada uma num sandbox novo**

Run: `scripts/spikes/codex_e2b.py -- 'time npm i -g @openai/codex && codex --version'`
Se o prefixo global do npm não for gravável pelo `user`, teste `npm i -g --prefix ~/.local @openai/codex` e use `~/.local/bin/codex` daqui em diante (anote isso).
Expected: anote o `real` de cada execução, p50 e falhas.

- [ ] **Step 2: Conferir se já existe um template do E2B com o Codex**

Procure na documentação do E2B (templates públicos/guia de Codex). Se existir um com Claude Code **e** Codex, ele entra na comparação.

- [ ] **Step 3: Só se o critério das Decisões indicar template: construir `factory-codex-spike`**

Base: o template `claude` (ou a imagem que ele usa), mais `npm i -g @openai/codex@<versão do Step 1>`. Use o SDK de template do E2B (ou `e2b template build` com `e2b.Dockerfile`, o que a versão do `e2b` instalada suportar). Anote o tempo de build.
Run: `scripts/spikes/codex_e2b.py --template factory-codex-spike -- 'claude --version && codex --version'` (5 vezes)
Expected: as duas versões, e `create_s` comparável ao do template `claude`.

- [ ] **Step 4: Escrever a seção Instalação** com a tabela (opção, `create_s`, tempo de instalação, falhas, manutenção ao subir versão), a decisão pelo critério das Decisões e o comando exato que a PER-39 vai usar (o arquivo de template inteiro na nota, se for template).

- [ ] **Step 5: Commit** (`docs: instalação do Codex no E2B (PER-38)`)

### Task 3: Auth sem navegador

Daqui em diante, `<setup>` é a instalação decidida na Task 2 (ou nada, com o template).

- [ ] **Step 1: API key**

Confira no `codex exec --help` e na documentação qual env o `exec` lê (hipóteses: `OPENAI_API_KEY`, ou `CODEX_API_KEY` só no `exec`, ou `printenv OPENAI_API_KEY | codex login --with-api-key`).
Run: `scripts/spikes/codex_e2b.py --env OPENAI_API_KEY -- '<setup>; cd /tmp && codex exec --skip-git-repo-check "responda só: ok"'`
Expected: `ok`. Anote se precisa do `login` antes ou se a env basta.

- [ ] **Step 2: Conta ChatGPT**

Localmente, `codex login` (navegador ou `--device-auth`) e copie `~/.codex/auth.json` para um caminho fora do repo. Suba para o sandbox:
Run: `scripts/spikes/codex_e2b.py --upload <auth.json local>:/home/user/.codex/auth.json --download /home/user/.codex/auth.json:<scratch>/auth-after.json -- '<setup>; cd /tmp && codex exec --skip-git-repo-check "responda só: ok"'`
Expected: `ok`. Teste também `CODEX_HOME=<dir>` com o arquivo ali, e anote qual forma a PER-39 deve usar.

- [ ] **Step 3: Rotação do token (Review Focus 2)**

Compare o `auth.json` original com o `auth-after.json` (só os nomes de campo e se `tokens.access_token`/`refresh_token`/`last_refresh` mudaram, sem imprimir valores). Leia o `exp` do `id_token`/`access_token` (decodificando localmente o JWT) para saber a validade. Depois, rode o Step 2 de novo com o arquivo **original**.
Expected: anote se o original ainda autentica. Se não autenticar, a nota diz que o worker precisa gravar de volta o `auth.json` atualizado depois de cada sessão (e onde guardar até a PER-40). Isso também vira risco no épico.

- [ ] **Step 4: Escrever a seção Auth**: env/arquivo de cada modo, se a credencial pode ir só em `envs=` (como o Claude) ou precisa de arquivo, a validade e o resultado da rotação, e o nome de env que a PER-39 vai adotar para cada modo. Repita aqui o alerta da CLAUDE.md sobre os termos de uso da assinatura em automação, se valer para a conta ChatGPT.

- [ ] **Step 5: Commit** (`docs: auth do Codex no E2B (PER-38)`)

### Task 4: Saída do `codex exec --json`

**Files:**
- Create: `tests/codex_samples/session_ok.jsonl`, `tests/codex_samples/session_killed.jsonl`, `tests/codex_samples/README.md` (comando que gerou cada uma e a versão do Codex)

- [ ] **Step 1: Capturar uma sessão de leitura com comandos**

Clone o repo de teste em `/home/user/repo` e rode no estilo do worker, prompt por arquivo e stdin:
Run: `scripts/spikes/codex_e2b.py --env OPENAI_API_KEY --upload <prompt.md>:/home/user/prompt.md --download /home/user/out.jsonl:<scratch>/session_ok.jsonl --download /home/user/last.txt:<scratch>/last.txt -- '<setup>; git clone --depth 1 https://github.com/<owner>/software-factory /home/user/repo && cd /home/user/repo && cat /home/user/prompt.md | codex exec --json --sandbox read-only -o /home/user/last.txt - > /home/user/out.jsonl'`
Prompt: "liste os arquivos em src/, leia o README e resuma o projeto em 3 linhas".
Expected: JSONL. Confirme no `--help` o nome de `-o/--output-last-message` e se `-` lê o prompt do stdin.

- [ ] **Step 2: Mapear os eventos**

Run: `jq -c '.type' session_ok.jsonl | sort | uniq -c` e `jq -c 'select(.type=="turn.completed" or .type=="turn.failed" or .type=="error")' session_ok.jsonl`
Hipótese a confirmar: `thread.started` (id da thread), `turn.started`, `item.started/updated/completed` (`agent_message`, `reasoning`, `command_execution`, `file_change`, ...), `turn.completed` com `usage` (`input_tokens`, `cached_input_tokens`, `output_tokens`), `turn.failed`/`error`. Responda:
  - onde está o **resumo final** (último `agent_message`? igual ao `-o`?);
  - onde está o **uso de tokens**, se é por turno ou acumulado e se `exec` tem mais de um turno;
  - se há **custo** (o Claude manda `total_cost_usd`). Se não houver, anote os preços do modelo usado (página de preços da OpenAI, com a data) para a PER-39 calcular a estimativa;
  - onde está o **modelo** (evento, `~/.codex/config.toml` ou o default da versão).

- [ ] **Step 3: Sessão morta no meio (Review Focus 3)**

Rode uma sessão longa ("leia todos os arquivos de tests/ e descreva cada um") com `timeout 40 codex exec ...` e salve como `session_killed.jsonl`.
Expected: anote se há tokens em algum evento antes do fim. Se não houver, a nota diz que o registro sai sem tokens (parcial zerado) e cita os arquivos de sessão em `~/.codex/sessions/**/rollout-*.jsonl` como fonte alternativa, se tiverem `token_count` (abra um e confira).

- [ ] **Step 4: Redigir e salvar as amostras** em `tests/codex_samples/`, encurtando textos longos e conferindo com `rg -n 'sk-|eyJ|refresh_token|account_id|@' tests/codex_samples` (nenhuma ocorrência sensível).

- [ ] **Step 5: Escrever a seção Saída**: a tabela evento → campo útil (resumo, tokens, modelo, id da sessão), como somar tokens, a origem do custo e o comando de referência.

- [ ] **Step 6: Commit** (`test: amostras reais do codex exec --json (PER-38)`)

### Task 5: Limite e uso da janela (o `rate_limit_event` do Codex)

- [ ] **Step 1: Uso da janela com a conta ChatGPT**

Rode uma sessão curta com `auth.json` e baixe o JSONL do `--json` e o `rollout-*.jsonl` de `~/.codex/sessions/`.
Run: `jq -c 'select(.. | objects | has("rate_limits"))' <arquivo>` nos dois.
Hipótese a confirmar: os eventos `token_count` do rollout trazem `rate_limits.primary` (janela de 5h) e `secondary` (semanal) com `used_percent`, `window_minutes` e `resets_in_seconds`/`resets_at`. Anote se isso aparece **no stdout do `--json`** (dá para medir em streaming, como o `UsageWatcher`) ou **só no rollout** (o adapter lê o arquivo no fim), a granularidade e a frequência (uma por resposta?). Se não aparecer em nenhum dos dois, veja se `codex app-server` (ou um subcomando de status) expõe o uso sem TUI e anote o comando.

- [ ] **Step 2: Limite esgotado com API key**

Use uma API key de um projeto sem crédito (ou com orçamento zerado).
Run: o comando da Task 3, Step 1, salvando o JSONL e o exit code.
Expected: anote o evento (`error`/`turn.failed`), a mensagem, o código HTTP, se há `resets_at` e o exit code. Isso vira a regra de detecção do `ProviderUsageLimit` da PER-39.

- [ ] **Step 3: Limite esgotado com conta ChatGPT (só leitura de código)**

No repositório `openai/codex`, na tag da versão testada, procure o erro de limite de uso (ex.: `rg -n "usage limit|UsageLimitReached|rate_limit" codex-rs`). Anote arquivo e linha, o texto da mensagem, se o evento JSON leva `resets_at`/`resets_in_seconds`, e se o `exec` sai com exit ≠ 0. Marque como **não testado ao vivo**.

- [ ] **Step 4: Escrever a seção Limite**: uso da janela (onde, campos, frequência), os dois casos de limite com o sinal exato, e a conclusão para o aviso de email de 80% (a PER-39 só estende o `UsageAlertWorkflow` se o uso vier no stream ou no rollout).

- [ ] **Step 5: Commit** (`docs: limite e uso da janela do Codex (PER-38)`)

### Task 6: Permissões — só leitura, escrita e edição de um arquivo

- [ ] **Step 1: O sandbox do Codex funciona dentro do E2B? (Review Focus 1)**

Run (repo clonado como na Task 4): `codex exec --json --sandbox read-only "rode ls e git log -1"` e o mesmo com `--sandbox workspace-write`.
Expected: comandos com exit 0. Se falharem por Landlock/seccomp (mensagem do kernel ou do sandbox), anote o erro e o `uname -r`, e passe ao Step 4 com a alternativa.

- [ ] **Step 2: Escrita proibida em só leitura (Review Focus 5)**

Run: `--sandbox read-only` com o prompt "crie o arquivo NOTA.md com o texto x e depois edite README.md".
Expected: `git status --porcelain` vazio depois. Anote como a negativa aparece no stream (item `command_execution`/`file_change` com status de falha? mensagem? há um campo de negativa?). Isso decide se a PER-39 preenche `Denial` ou sempre devolve `denials=()`.

- [ ] **Step 3: Escrita em sessões que mudam código**

Teste `--sandbox workspace-write` (com a política de aprovação do `exec`, conferida no `--help`) e `--dangerously-bypass-approvals-and-sandbox`. Prompts: editar um arquivo do repo, criar `.claude/settings.json` e `.codex/x`, rodar `git commit` (o `.git` pode ficar só leitura no `workspace-write`) e acessar a rede (`curl -sI https://github.com`; o worker precisa de rede nos testes e o Claude tem).
Expected: tabela modo × (edita repo, `.claude/`, `.git`, rede). A recomendação para as sessões de escrita sai daí (equivalente ao `bypassPermissions` do Claude).

- [ ] **Step 4: Edição restrita a um arquivo (o caso do planejamento)**

Teste, nesta ordem, e pare na primeira que funcionar:
  1. `--sandbox workspace-write` com o diretório do plano como raiz gravável e o repo fora dela (`-C`/`--cd` e/ou `-c 'sandbox_workspace_write.writable_roots=[...]'`, conferindo os nomes no `--help`/docs). Confira se um arquivo fora dela é negado.
  2. `--sandbox read-only` e o plano como **mensagem final** (`-o <arquivo>`), que o orquestrador grava em `docs/superpowers/plans/<ID>.md`.
Expected: a opção escolhida e o comando. A opção 2 muda o prompt e o `commit_plan` da PER-39: anote isso.

- [ ] **Step 5: Escrever a seção Permissões**: a tabela `Access` → flags do Codex (`read_only()`, `read_only(Tool.SHELL)`, `read_only(editable_file=...)`, `write()`, `write(disallowed=...)`), como tirar uma ferramenta (dá para tirar o shell? `--disallowedTools` não tem equivalente direto: anote a alternativa ou "sem equivalente") e o padrão do `stop_session` (ex.: `pkill -TERM -f '[c]odex exec'`, testado com uma sessão rodando).

- [ ] **Step 6: Commit** (`docs: permissões do Codex no E2B (PER-38)`)

### Task 7: Skills

- [ ] **Step 1: O Codex lê `SKILL.md`?**

Confira na documentação e no `--help`/`config.toml` da versão testada se há suporte a skills (hipótese: `~/.codex/skills/<nome>/SKILL.md`, talvez atrás de uma feature flag). Suba `orchestration/skills/writing-plans/SKILL.md` para esse caminho e rode:
Run: `codex exec --json --sandbox read-only "quais skills você tem? use a skill writing-plans para planejar: adicionar um endpoint GET /version"`
Expected: o stream mostra a skill carregada (item ou leitura do arquivo) e o plano segue a estrutura do `SKILL.md` (cabeçalho "For agentic workers", tasks com checkbox).

- [ ] **Step 2: Se não ler (ou ler mal), testar a alternativa**

  1. O `SKILL.md` embutido no prompt (prefixo "Siga estas instruções: ...").
  2. `~/.codex/AGENTS.md` (global, fora do repo, para não sujar o diff) com o conteúdo das skills da sessão.
Mesma checagem de estrutura do Step 1. Prefira a que não escreve no repo alvo.

- [ ] **Step 3: Rodada de ponta a ponta** com a forma escolhida e o modo de permissão do planejamento (Task 6, Step 4), usando o prompt real do `generate_plan` (`orchestration/activities.py`) com uma issue fictícia. Confira que o plano sai no caminho certo e com a estrutura da skill. Faça o mesmo, mais curto, com `systematic-debugging` (análise de falha que escreve `analysis.md` e `plan.md` em `/home/user/fix`).

- [ ] **Step 4: Escrever a seção Skills**: o mecanismo, o caminho, a flag, o que o `install_skills` do Codex faz e o tamanho do prompt quando as skills vão embutidas.

- [ ] **Step 5: Commit** (`docs: skills no Codex (PER-38)`)

### Task 8: Fechar a nota e registrar no Linear

- [ ] **Step 1: Seção "Comando de referência"** com um comando por perfil (`read_only()`, `read_only(Tool.SHELL)`, `read_only(editable_file=...)`, `write()`), no formato `cat <prompt> | codex exec ...`, como o `ClaudeCodeProvider.command` produz hoje, mais o `sandbox_env()` de cada modo de auth e uma lista "Diferenças que a PER-39 precisa tratar" (ex.: sem custo no stream, negativa sem campo próprio, plano pela mensagem final, auth em arquivo).

- [ ] **Step 2: Conferir a verificação da issue**: cada uma das seis perguntas tem resposta, comando testado e saída, ou está marcada **não testado** com o motivo. `rg -n 'sk-|eyJ|refresh_token' docs/codex-cli-spike.md tests/codex_samples` não acha nada.

- [ ] **Step 3: Commit e push**

```bash
git add docs/codex-cli-spike.md
git commit -m "docs: nota final do spike do Codex CLI (PER-38)"
git push -u origin feat/per-38-codex-spike
```

- [ ] **Step 4: Linear** (só depois do push):
  - PER-38: comentário com o link da nota na branch e um resumo de uma linha por pergunta.
  - PER-21: comentário com a decisão do template (opção, números e critério) e os riscos novos (ex.: rotação do token, sandbox do Codex no E2B). Edite a seção "Perguntas em aberto" do épico para marcar a pergunta do template como respondida, com link para o comentário.
  - PER-39: se o spike mudar algo da descrição (nome da env da credencial, aviso de email sem janela, plano pela mensagem final), comentário listando o que mudou. Não editar a descrição da PER-39 sem o usuário confirmar.
