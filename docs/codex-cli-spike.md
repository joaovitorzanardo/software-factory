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

## Saída

## Limite

## Permissões

## Skills

## Comando de referência
