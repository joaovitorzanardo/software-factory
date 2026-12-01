# Plano de implementação de permissões da Software Factory

> Execute as etapas na ordem apresentada. Use `superpowers:executing-plans` ou `superpowers:subagent-driven-development` para a implementação.

**Objetivo.** Permitir que as sessões de implementação e correção editem `.claude/` (e demais caminhos protegidos do Claude Code), fazer o loop de correção perceber e parar diante de uma negativa ou de uma sessão sem progresso, e permitir que a Factory faça merge sem pedir aprovação por arquivo sensível.

**Arquitetura.** As sessões que escrevem código passam a rodar em `bypassPermissions` dentro do sandbox E2B descartável; planejamento e lentes da review continuam com ferramentas restritas. O resultado de cada sessão vira um `SessionResult` estruturado que alimenta o loop de correção e o Linear. A confirmação de arquivos sensíveis antes do merge vira uma opção do worker, registrada no `RepoTarget` de cada execução; testes, review e validação do SHA continuam obrigatórios.

**Stack.** Python, Claude Code em modo headless, E2B, Temporal, GitHub App e Linear. Use as dependências existentes.

**Especificação.** [PER-23](https://linear.app/joao-vitor-zanardo/issue/PER-23/sessoes-do-claude-no-sandbox-nao-conseguem-editar-claude-e-o-fix-loop), [PER-12](https://linear.app/joao-vitor-zanardo/issue/PER-12/nao-precisar-de-aprovacao-para-mexer-em-arquivos-senssiveis) e [caso FACTX-73](https://linear.app/joao-vitor-zanardo/issue/FACTX-73/report-rendering-skeleton#comment-c7896a31-b629-4037-8bf5-bcb9f8f2b155).

## Escopo e decisões

- Implemente no repo `software-factory`, em PRs separados para PER-23 (§1 e §2) e PER-12 (§3). Valide num repo descartável antes de rodar contra `ai-product-researcher`.
- **Permissão de escrita (PER-23).** A documentação do Claude Code diz que regras `Edit(...)` não pré-aprovam caminhos protegidos, mas que `bypassPermissions` permite escrita neles. [Caminhos protegidos do Claude Code](https://code.claude.com/docs/en/permission-modes#protected-paths) As sessões de implementação e correção já têm `Bash` irrestrito num sandbox descartável, então a proteção de `.claude/` não acrescenta isolamento real; o controle continua nos testes, na review e no merge. Use `bypassPermissions` só nessas sessões. Planejamento, análise de falha e lentes/triagem da review mantêm `--allowedTools` restrito.
- **Confirmação de arquivos sensíveis (PER-12).** A issue pede o fluxo automático de ponta a ponta, sem aprovação por arquivo sensível. Adicione ao worker a opção `FACTORY_CONFIRM_SENSITIVE_FILES` (default `true`, preserva o comportamento atual). Com `false`, a review aprovada e verde segue direto para o merge. A opção vem do ambiente do worker, nunca do repo alvo, para que uma PR não consiga mudá-la.
- **Fora do escopo.** Diagnóstico de falhas de ambiente (registry, cache), permissão `Workflows: write` do GitHub App, recusa de merge por ruleset e ficha de onboarding de repos não fazem parte destas issues. Abra uma issue separada para isso. A única parte que entra aqui é não tratar uma recusa de capacidade como defeito de código (§1).
- **Deploy.** Siga a convenção do `CLAUDE.md`: faça o deploy sem nenhum `plan-issue-*`, `implement-issue-*` ou `review-issue-*` rodando (espere ou termine-os). Não use `workflow.patched`. Se houver workflow esperando resposta humana há dias e não for possível terminá-lo, reavalie antes do deploy.

## Pontos de verificação

- Um evento `result` com subtipo `success` e `permission_denials` não vazio deve aparecer como bloqueio, mesmo com outras edições válidas (§1).
- Uma sessão de correção sem mudanças (`local_sha == base_sha`) e testes vermelhos deve gerar uma pergunta no Linear com o motivo, e não uma nova tentativa igual (§1).
- Uma resposta humana depois de um bloqueio dispara no máximo uma nova sessão; se a mesma negativa se repetir, a Factory pergunta de novo em vez de abrir outra rodada de 5 tentativas (§1).
- Uma sessão de implementação ou correção consegue editar `.claude/commands/*.md` no E2B com a versão do template (§2).
- Com `FACTORY_CONFIRM_SENSITIVE_FILES=false`, uma PR aprovada e verde com arquivo sensível é mergeada sem comentário de aprovação, e um novo SHA entre review e merge continua forçando nova review (§3).

## 1. Registrar a negativa e parar o loop sem progresso — PER-23

**Arquivos.** `orchestration/{activities,models,sessions}.py`, `orchestration/review_activities.py`, `orchestration/review_workflow.py` e os testes correspondentes em `tests/`. Todos os caminhos de código neste plano são relativos a `src/software_factory/`.

- [ ] Reproduza em E2B numa cópia de teste, com o comando headless atual e a versão do Claude Code do template. Salve em `tests/stream_samples.py` uma amostra sanitizada do stream com o evento `result` de uma edição negada em `.claude/commands/research-week.md` e outra de uma edição em arquivo comum. Confirme a forma do campo `permission_denials` do evento `result` (ferramenta, `tool_use_id`, `tool_input`) nessa versão.
- [ ] Em `models.py`, defina `SessionResult(summary: str, denied: tuple[Denial, ...] = (), permission_denied: bool = False)` e `Denial(tool: str, path: str | None)`. Em `activities.py`, crie `parse_session_result(stdout: str) -> SessionResult`, que lê o `result` final e seu `permission_denials`, inclusive quando o subtipo é `success`. Negativa sem caminho identificável vira `Denial(tool, None)`. Limite o tamanho do resumo e redija segredos antes de devolver o resultado (ele vai para o histórico do Temporal e para o Linear). Mantenha `parse_result` para os consumidores de texto existentes.
- [ ] Faça `implement_plan`, `implement_fix` e `implement_review_fix` devolverem `SessionResult`. Em `FixAttempt`, inclua o resumo e as negativas da sessão ao lado da saída de testes e do indicador de progresso (`local_sha != base_sha`). Faça `analyze_failure` e as mensagens no Linear consumirem esse diagnóstico sanitizado, para a próxima análise ver o motivo real.
- [ ] Em `_fix_until_green` (`sessions.py`):
  - com negativa confirmada, preserve o checkpoint parcial quando houver mudanças e pergunte no Linear (mecanismo existente de pergunta + signal `human_answer`) com etapa, ferramenta e caminho quando disponíveis;
  - com testes vermelhos e zero alterações, pergunte no Linear com o resumo da sessão, em vez de contar mais uma tentativa e repetir;
  - a resposta humana dispara **uma** nova sessão, não uma rodada de `MAX_FIX_ATTEMPTS`; se a nova sessão repetir a mesma negativa (mesmo conjunto de `Denial`) ou de novo não mudar nada, pergunte outra vez;
  - a mensagem no Linear diz como destravar: mudar algo no repo/issue e responder, ou mover a issue para fora de `In Progress` e de volta para recomeçar com a configuração atual do worker;
  - preserve o caminho que aceita testes verdes sem novo commit após um checkpoint válido.
- [ ] No `implement_plan` inicial, uma negativa sem mudanças deve gerar a mesma pergunta, em vez de falhar o workflow em `commit_implementation` com "nenhuma mudança".
- [ ] Adicione regressões para: negativa com evento `success`, negativa sem caminho, negativa com mudanças parciais, tentativa sem mudanças com testes vermelhos, resposta humana seguida da mesma negativa (pergunta de novo, sem rodada de 5), correção verde sem novo diff sobre um checkpoint, e o mesmo comportamento na correção disparada durante a review.
- [ ] Rode `PYTHONPATH=src python3 -m unittest discover -s tests`.

## 2. Liberar escrita em caminhos protegidos nas sessões que implementam — PER-23

**Arquivos.** `orchestration/activities.py`, `orchestration/review_activities.py`, `CLAUDE.md`, `README.md` e testes correspondentes.

- [ ] Em `implement_command()`, `fix_command()` e no comando de `implement_review_fix`, troque `--allowedTools "..."` por `--permission-mode bypassPermissions`. Em bypass o `--allowedTools` não restringe nada; se alguma ferramenta precisar ficar de fora, use `--disallowedTools`. Não mude `plan_command`, o comando de análise de falha nem as lentes/triagem da review.
- [ ] Confirme que o processo do Claude no template E2B não roda como root (o Claude Code recusa bypass como root fora de um sandbox reconhecido). Se rodar, ajuste o usuário do comando antes de seguir.
- [ ] Mantenha nos prompts as proibições atuais (não apagar/enfraquecer testes, não mudar `.factory.toml`) e acrescente: não editar `.claude/settings*.json` nem hooks, a menos que a issue peça.
- [ ] Teste unitário dos comandos: implementação e correção usam bypass; planejamento, análise e lentes continuam sem bypass e com a lista restrita.
- [ ] Smoke test no E2B, num repo descartável: uma issue que só altera um `.claude/commands/teste.md`. Confirme a edição no diff, a execução do `test_command` e o commit com a conta do GitHub App. Se a versão do template ainda negar a escrita em bypass, pare e volte ao plano B abaixo; o diagnóstico da §1 deve mostrar a negativa no Linear.
- [ ] Atualize `CLAUDE.md` e `README.md` (seção do Claude Code headless e do `ImplementIssueWorkflow`) com o modo de permissão de cada sessão.

**Plano B (só se o smoke test falhar).** O worker aplica a edição fora do Claude: a sessão propõe o conteúdo num arquivo JSON fora do checkout (`path`, `base_sha256`, `content`), o worker valida a proposta inteira (caminho literal dentro do checkout, sem symlink, arquivo rastreado, hash atual, sem duplicatas, limites de tamanho) e grava por operação de arquivo. Escreva esse desenho num plano próprio antes de implementar.

## 3. Merge sem aprovação de arquivos sensíveis — PER-12

**Arquivos.** `config.py`, `orchestration/{models,repo_activities,review_activities,review_workflow}.py`, `docker-compose.yml`, `.env.example`, `tests/{test_review_activities,test_review_workflow,test_repo_activities}.py`.

- [ ] Adicione `FACTORY_CONFIRM_SENSITIVE_FILES` a `FactorySettings` (booleano, default `true`; valor inválido falha na inicialização). Passe para o `docker-compose.yml` e documente no `.env.example`.
- [ ] Acrescente `confirm_sensitive_files: bool = True` a `RepoTarget` e preencha em `resolve_repo` a partir da configuração do worker, para que a decisão fique registrada no histórico do Temporal de cada execução. Não leia essa opção do `.factory.toml` nem de qualquer arquivo do repo alvo.
- [ ] Preserve a detecção de `sensitive_files` em `review_pull`. Faça o diff identificar os dois lados de renomeações (`--name-status -M`, ou `--no-renames`), para que mover um arquivo sensível seja detectado.
- [ ] Em `review_workflow.py`, pergunte antes do merge só quando `report.sensitive_files` não estiver vazio **e** `target.confirm_sensitive_files` for verdadeiro. Com a confirmação desligada, liste os arquivos sensíveis no comentário de resumo da rodada, para ficar registrado. Mantenha os testes vermelhos bloqueando a review, a validação do SHA no merge e a nova review quando o head muda.
- [ ] Teste: opção ligada (pergunta como hoje), opção desligada com arquivo sensível (merge direto e arquivos listados no resumo), renomeação de arquivo sensível detectada, PR que altera `.factory.toml` não muda a opção, testes vermelhos e troca de SHA antes do merge.
- [ ] Rode os testes da Factory e verifique num repo descartável o caminho completo de implementação, push, review e merge sem comentário de aprovação com uma alteração em `.claude/commands/`. Atualize a seção de review do `CLAUDE.md` e o `README.md`.

## Ativação e rollback

- [ ] Entregue a §1 primeiro, depois a §2 e por último a §3. Rode a suíte da Factory e o smoke test do E2B/GitHub após cada mudança de comportamento. Faça cada deploy sem workflows da Factory rodando.
- [ ] Rollback da §2: volte os comandos para `--allowedTools`; o diagnóstico da §1 continua mostrando as negativas. Rollback da §3: `FACTORY_CONFIRM_SENSITIVE_FILES=true` e reinicie o worker; execuções em andamento mantêm o valor registrado no `RepoTarget` e precisam ser reiniciadas (mover a issue para fora do status e de volta) para usar o novo valor.
