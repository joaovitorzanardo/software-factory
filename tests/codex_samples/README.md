# Amostras reais do Codex CLI (PER-38)

Capturadas em 2026-12-02 com `codex-cli 0.173.0` (`@openai/codex@0.173.0`) no template `claude` do
E2B, conta ChatGPT (plano `plus`, modelo `gpt-6.2-sol`), repo `software-factory` clonado em
`/home/user/repo`. Ver `docs/codex-cli-spike.md`.

Redação: strings acima de 240 caracteres foram cortadas (`…[N caracteres cortados]`); dos rollouts
só ficaram `turn_context` (campos `cwd`, `approval_policy`, `model`, `sandbox_policy`,
`permission_profile`), `token_count`, `task_started` e `task_complete`. `session_meta` (tem ids de
usuário e conta) e as mensagens foram removidos.

| Arquivo | Origem | Comando |
|---|---|---|
| `session_ok.jsonl` | stdout do `--json` | `cat prompt.md \| codex exec --json --sandbox read-only -o /home/user/last.txt - > out.jsonl` com o prompt "Liste os arquivos em src/, leia o README e resuma o projeto em 3 linhas." |
| `rollout_ok.jsonl` | `$CODEX_HOME/sessions/**/rollout-*.jsonl` da mesma sessão | — |
| `session_killed.jsonl` | stdout do `--json` | o mesmo com `timeout 40 codex exec ...` e o prompt "Leia todos os arquivos de tests/, um por um com cat, e descreva cada um em detalhe." (exit 124) |
| `rollout_killed.jsonl` | rollout da sessão morta | — |
