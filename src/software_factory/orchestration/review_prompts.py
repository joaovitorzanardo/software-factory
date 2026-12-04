"""Prompts da review automática (lentes, triagem e correção)."""

import textwrap
from collections.abc import Mapping, Sequence

from software_factory.orchestration.activities import (
    _clarifications_section,
    _fence,
    _issue_section,
    _NO_TEST_TAMPERING,
    PROTECTED_AGENT_CONFIG,
    READ_ONLY_REPO_NOTE,
    REPO_DIR,
    SECURITY_CHECKLIST,
    plan_path,
)
from software_factory.orchestration.review_scope import (  # noqa: F401 (reexporta SENSITIVE_PATTERNS)
    SENSITIVE_PATTERNS,
    is_sensitive,
    open_findings,
)
from software_factory.orchestration.review_triage import (
    FINDING_DETAIL_CAP,
    Decision,
    LensFinding,
    LensReport,
)
from software_factory.orchestration.models import (
    ReviewFinding,
    ReviewFixRequest,
    ReviewRequest,
    ReviewRound,
)

# Arquivos da review fora do repo (nunca commitados).
REVIEW_DIR = "/home/user/review"
CORRECTNESS_PATH = f"{REVIEW_DIR}/correctness.json"
SECURITY_PATH = f"{REVIEW_DIR}/security.json"
_READ_ONLY = (
    "A review é só leitura: não edite arquivos do repo, não faça commit, checkout, stash nem "
    "nada que mude o working tree, o índice ou o HEAD. Use `git diff`, `git show` e `git log`."
)

_TRIAGE_RULES = """- `fix`: o problema foi confirmado no código, é `critical` ou `important` e foi
  introduzido pela PR ou está no escopo da issue. Bloqueia o merge.
- `issue`: é real, mas fica fora do escopo da issue, é código antigo que a PR não tocou ou o
  custo de corrigir agora não compensa, e mesmo assim merece acompanhamento. Vira uma issue nova
  no Linear.
- `note`: é real e pequeno (`minor`). Só aparece no comentário de resumo da rodada.
- `reject`: é falso positivo ou está errado. Registre a razão técnica em `reason`.
- `ask`: só para decisão grande (mudar o escopo ou os requisitos da issue, mudar a arquitetura do
  plano, mudar o comportamento esperado por testes existentes, adicionar dependência, migração de
  dados). Vira pergunta no Linear.
- Achado `minor` nunca vira `fix`.
- Achado de `security` `critical` nunca vira `note` nem `issue`: ou `fix`, ou `ask`, ou `reject`
  com a prova em `reason`."""


def sensitive_files(paths: list[str]) -> tuple[str, ...]:
    """Arquivos do diff que casam com SENSITIVE_PATTERNS, na ordem do diff."""
    return tuple(p for p in paths if is_sensitive(p))


def _review_context(request: ReviewRequest) -> str:
    return f"{_clarifications_section(request.clarifications)}{_issue_section(request.issue)}"


_REPO_LOCATION = f"O repositório está em `{REPO_DIR}`: rode `git` e os testes lá. {READ_ONLY_REPO_NOTE}"


def _lens_output_section(path: str) -> str:
    return f"""Confirme cada achado no código antes de reportar: abra o arquivo na linha; sem
confirmação, não reporte.

Grave `{path}` com JSON válido, exatamente neste schema (e não escreva em nenhum outro lugar):

```json
{{"summary": "resumo da review",
  "findings": [{{"severity": "critical|important|minor", "file": "caminho/no/repo", "line": 12,
                "title": "título curto", "detail": "o problema e como corrigir",
                "evidence": "o trecho ou o raciocínio que confirma no código"}}]}}
```

`line` pode ser `null`. Sem achados, `findings` é `[]`. `detail` e `evidence` com até
{FINDING_DETAIL_CAP} caracteres."""


_HISTORY_INSTRUCTION = """Se um achado já aparece nas rodadas anteriores abaixo, repita exatamente o
mesmo `file` e o mesmo `title` dele (o título é a chave de comparação entre rodadas). Não reporte de
novo um achado `reject` sem evidência nova. Também não reporte de novo um achado que a sessão de
correção recusou com motivo técnico (nas notas da correção da rodada), salvo com evidência nova."""


def delta_command(previous_sha: str) -> str:
    """Comando que lista os commits da branch desde a rodada anterior.

    `--first-parent --cc`: o código da default trazido por merge fica fora e só a resolução de
    conflito do merge entra; `--no-renames`: rename puro aparece com cabeçalhos `---`/`+++`.
    """
    return f"git log -p --cc --first-parent --no-renames --reverse {previous_sha}..HEAD"


def _delta_step(request: ReviewRequest) -> str:
    return (
        f"Revise **só o delta** desde a rodada anterior: `{delta_command(request.previous_sha)}` "
        "(commits da branch; dos merges da default só entra a resolução de conflito). Responda: as "
        "correções resolvem os achados em aberto abaixo, e as linhas alteradas introduzem algum "
        "problema novo? Não reporte código novo fora do delta (os achados em aberto abaixo são a "
        "exceção: repita os que continuam, mesmo fora do delta)."
    )


def _open_findings_section(request: ReviewRequest) -> str:
    items = "\n\n".join(
        f"- {_finding_line(f)}\n\n  Decisão: `{f.decision}`"
        for f in open_findings(request.history, request.previous_sha)
    )
    return (
        "## Achados em aberto\n\n"
        "Achado resolvido pelas correções: não reporte. Achado que continua aberto: repita o "
        "mesmo `file` e o mesmo `title`.\n\n"
        f"{items or '(nenhum)'}\n\n"
    )


def _lens_tail(request: ReviewRequest, delta: bool = False) -> str:
    history = _history_section(request.history)
    instruction = f"{_HISTORY_INSTRUCTION}\n\n" if history else ""
    opened = _open_findings_section(request) if delta else ""
    return f"{opened}{instruction}{history}{_review_context(request)}"


def build_correctness_prompt(request: ReviewRequest, skills_dir: str, delta: bool = False) -> str:
    template = f"{skills_dir}/requesting-code-review/code-reviewer.md"
    plan = plan_path(request.issue.identifier)
    if delta:
        first = f"""1. {_delta_step(request)}
   Leia `{template}` só para a definição de severidade (ignore os placeholders e o formato de
   saída do template) e **não** despache subagente. Use o plano em `{plan}` e a issue abaixo
   como requisitos."""
    else:
        first = f"""1. Leia `{template}` e faça **você mesmo** a review descrita no prompt do template, **sem
   despachar subagente**. Use do template só o que checar e a definição de severidade, e
   ignore o formato de saída do template. Preencha os placeholders assim:
   - DESCRIPTION: a issue {request.issue.identifier} abaixo.
   - PLAN_OR_REQUIREMENTS: o plano em `{plan}` e a issue abaixo.
   - BASE_SHA: `{request.base_sha}`
   - HEAD_SHA: `HEAD`"""
    return f"""Faça a code review da PR da issue abaixo (lente de corretude).

{_REPO_LOCATION}

{first}
2. {_READ_ONLY}
3. {_lens_output_section(CORRECTNESS_PATH)}
4. Não faça perguntas; termine com um resumo curto.

{_lens_tail(request, delta)}"""


def build_security_prompt(request: ReviewRequest, delta: bool = False) -> str:
    checklist = textwrap.indent(SECURITY_CHECKLIST, "   ")
    scope = (
        _delta_step(request)
        if delta
        else f"Revise o diff `git diff {request.base_sha}..HEAD`"
    )
    return f"""Faça a review de segurança da PR da issue abaixo.

{_REPO_LOCATION}

1. {scope} (e o código ao redor, quando
   precisar). Checklist:
{checklist}
2. {_READ_ONLY}
3. {_lens_output_section(SECURITY_PATH)}
4. Não faça perguntas; termine com um resumo curto.

{_lens_tail(request, delta)}"""


def _finding_line(f: ReviewFinding) -> str:
    # Título, detalhe, motivo e resumo vêm do LLM (e do código revisado): sempre cercados.
    where = f"{f.file}:{f.line}" if f.line is not None else f.file
    return f"[{f.lens}/{f.severity}] `{where}`, título:\n\n{_fence(f.title)}"


def _history_section(history: tuple[ReviewRound, ...]) -> str:
    if not history:
        return ""
    rounds = []
    for r in history:
        items = "\n\n".join(
            f"- {_finding_line(f)}\n\n  Decisão: `{f.decision}`, motivo:\n\n{_fence(f.reason)}"
            for f in r.findings
        )
        notes = f"\n\nResumo da correção:\n\n{_fence(r.fix_notes)}" if r.fix_notes else ""
        rounds.append(
            f"### Rodada {r.number}\n\nResumo:\n\n{_fence(r.summary)}\n\n"
            f"{items or '- (sem achados)'}{notes}"
        )
    return "## Rodadas anteriores\n\n" + "\n\n".join(rounds) + "\n\n"


def _lens_finding_section(
    id_: int, f: LensFinding, decided: Decision | None, no_fix: bool = False
) -> str:
    where = f"{f.file}:{f.line}" if f.line is not None else f.file
    status = (
        f"decidido em código: `{decided.decision}`" if decided is not None else "**decida**"
    )
    if no_fix and decided is None:
        status += " (`fix` proibido nesta rodada)"
    return (
        f"### Achado {id_}: [{f.lens}/{f.severity}] {status}\n\n"
        f"Arquivo:\n\n{_fence(where)}\n\nTítulo:\n\n{_fence(f.title)}\n\n"
        f"Detalhe:\n\n{_fence(f.detail)}\n\nEvidência:\n\n{_fence(f.evidence)}"
    )


def build_triage_prompt(
    request: ReviewRequest,
    reports: Sequence[LensReport],
    decided: Mapping[int, Decision],
    no_fix: frozenset[int] = frozenset(),
) -> str:
    summaries = "\n\n".join(f"Lente `{r.lens}`:\n\n{_fence(r.summary)}" for r in reports)
    findings = [f for r in reports for f in r.findings]
    sections = "\n\n".join(
        _lens_finding_section(i, f, decided.get(i), i in no_fix) for i, f in enumerate(findings, start=1)
    )
    return f"""Faça a triagem dos achados de review da PR da issue abaixo.
Você não tem ferramentas: decida só com o que está aqui (os achados já foram confirmados no código
pelas lentes, com evidência).

## Resumos das lentes

{summaries}

## Achados

{sections or "(sem achados)"}

## Regras de decisão

Decida só os achados marcados "**decida**", com `fix`, `issue`, `ask` ou `reject` (`note` nunca é
decisão sua; para `security` `critical`, só `fix`, `ask` ou `reject`):

{_TRIAGE_RULES}
- Na rodada seguinte, `important` marcado `fix` proibido vira `issue`, `ask` ou `reject`.
- Achado igual a um de rodada anterior ou ao da outra lente: mantenha a decisão anterior ou use
  `reject` como duplicado, citando qual.
- Respeite as decisões da pessoa listadas abaixo, se houver.

## Saída

Responda só com o JSON, sem outro texto, exatamente neste schema, com um item por achado a decidir:

```json
{{"summary": "resumo da rodada inteira",
  "decisions": [{{"id": 2, "decision": "fix|issue|ask|reject", "reason": "por que essa decisão"}}]}}
```

`reason` com até {FINDING_DETAIL_CAP} caracteres. Num `ask`, `reason` traz a pergunta, as opções e a
sua recomendação.

{_history_section(request.history)}{_review_context(request)}"""


def build_review_fix_prompt(request: ReviewFixRequest, test_command: str) -> str:
    items = "\n\n".join(
        f"### Achado {i}: {_finding_line(f)}\n\nDetalhe:\n\n{_fence(f.detail)}\n\n"
        f"Por que corrigir:\n\n{_fence(f.reason)}"
        + (f"\n\nEvidência:\n\n{_fence(f.evidence)}" if f.evidence else "")
        for i, f in enumerate(request.findings, start=1)
    )
    return f"""Corrija os achados da review (rodada {request.round}) da PR da issue abaixo.

- Corrija **só** os achados listados, um de cada vez, com TDD (teste primeiro, ver falhar,
  corrigir, ver passar).
- Use a skill `receiving-code-review`: confira cada achado no código antes de mudar. Se um
  achado se mostrar errado ao implementar, não o corrija e explique o motivo técnico no resumo
  final.
- Os testes do repo rodam com `{test_command}`; rode até ficar verde antes de terminar.
- {_NO_TEST_TAMPERING}
- {PROTECTED_AGENT_CONFIG}
- Faça commits locais. **Não** faça `git push` nem mexa em remotes; o push é feito depois, fora
  daqui.
- Não faça perguntas; termine com um resumo que diga, achado por achado, o que foi feito (ou por
  que não foi).

## Achados a corrigir

{items}

{_clarifications_section(request.clarifications)}{_issue_section(request.issue)}"""
