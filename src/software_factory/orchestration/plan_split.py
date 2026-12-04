"""Divisão de planos grandes (PER-50): tamanho do plano, partes propostas e textos.

Tudo puro e determinístico: roda dentro do `PlanIssueWorkflow`.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass

from software_factory.orchestration.models import PlanIssueInput, SplitLimits, SubIssue

SPLIT_SECTION = "Divisão proposta"
DIVIDE = "dividir"
PROCEED = "seguir"

# Formato da seção que o planejador escreve no fim do plano (o prompt usa o mesmo texto).
SPLIT_SECTION_FORMAT = f"""## {SPLIT_SECTION}

### Parte 1: <título da sub-issue>
Tarefas: 1, 2
<escopo em 1 a 3 frases>"""

_TASK_HEADING = re.compile(r"^###\s+(?:Task|Tarefa)\s+(\d+)\s*:?\s*(.*)$")
_SECTION_HEADING = re.compile(r"^##\s")
_FILE_LINE = re.compile(r"^\s*[-*]\s+(?:Create|Modify|Test|Criar|Modificar|Teste):\s*`([^`]+)`")
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
_PART_HEADING = re.compile(r"^###\s+Parte\s+\d+\s*:?\s*(.*)$")
_PART_TASKS = re.compile(r"^Tarefas\s*:\s*(.*)$", re.IGNORECASE)


def _outside_fences(lines: list[str]) -> list[bool]:
    """Para cada linha, True se está fora de bloco cercado (```` ``` ```` ou `~~~`).

    As linhas da cerca contam como dentro: cabeçalhos de exemplo dentro de blocos não são
    estrutura do plano.
    """
    flags = []
    fence: str | None = None
    for line in lines:
        marker = line.lstrip()[:3]
        if fence is None and marker in ("```", "~~~"):
            fence = marker
            flags.append(False)
        elif fence is not None:
            if marker == fence:
                fence = None
            flags.append(False)
        else:
            flags.append(True)
    return flags


@dataclass(frozen=True)
class PlanTask:
    number: int
    title: str
    files: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class PlanSize:
    tasks: int
    files: int


@dataclass(frozen=True)
class SplitPart:
    title: str
    scope: str
    tasks: tuple[int, ...]


def parse_tasks(plan: str) -> list[PlanTask]:
    """Tarefas `### Task N:` (ou `### Tarefa N:`) do plano, com os arquivos dos blocos de arquivos."""
    tasks: list[PlanTask] = []
    current: tuple[int, str, list[str]] | None = None

    def close() -> None:
        if current is None:
            return
        number, title, lines = current
        files: list[str] = []
        for line, outside in zip(lines, _outside_fences(lines)):
            match = _FILE_LINE.match(line) if outside else None
            if match:
                path = _LINE_SUFFIX.sub("", match.group(1).strip())
                if path not in files:
                    files.append(path)
        tasks.append(PlanTask(number, title, tuple(files), "\n".join(lines).rstrip()))

    lines = plan.splitlines()
    for line, outside in zip(lines, _outside_fences(lines)):
        if not outside:
            if current is not None:
                current[2].append(line)
            continue
        heading = _TASK_HEADING.match(line)
        if heading:
            close()
            current = (int(heading.group(1)), heading.group(2).strip(), [line])
        elif _SECTION_HEADING.match(line):
            close()
            current = None
        elif current is not None:
            current[2].append(line)
    close()
    return tasks


def plan_size(plan: str) -> PlanSize:
    tasks = parse_tasks(plan)
    files = {path for task in tasks for path in task.files}
    return PlanSize(tasks=len(tasks), files=len(files))


def exceeds(size: PlanSize, limits: SplitLimits) -> bool:
    return (limits.max_tasks > 0 and size.tasks > limits.max_tasks) or (
        limits.max_files > 0 and size.files > limits.max_files
    )


def _section(plan: str, name: str) -> str | None:
    """Corpo da seção `## name` (sem o cabeçalho), até a próxima `## `, uma tarefa ou `---`.

    None se a seção não existe.
    """
    lines = plan.splitlines()
    outside = _outside_fences(lines)
    for i, line in enumerate(lines):
        if outside[i] and line.strip() == f"## {name}":
            body: list[str] = []
            for rest, rest_outside in zip(lines[i + 1 :], outside[i + 1 :]):
                if rest_outside and (
                    _SECTION_HEADING.match(rest) or _TASK_HEADING.match(rest) or rest.strip() == "---"
                ):
                    break
                body.append(rest)
            return "\n".join(body).strip()
    return None


def _planner_parts(plan: str, numbers: list[int]) -> list[SplitPart] | None:
    section = _section(plan, SPLIT_SECTION)
    if section is None:
        return None
    parts: list[SplitPart] = []
    title: str | None = None
    tasks: tuple[int, ...] | None = None
    scope: list[str] = []

    def close() -> bool:
        if title is None:
            return True
        if tasks is None:
            return False
        parts.append(SplitPart(title, "\n".join(scope).strip(), tasks))
        return True

    for line in section.splitlines():
        heading = _PART_HEADING.match(line)
        if heading:
            if not close():
                return None
            title, tasks, scope = heading.group(1).strip(), None, []
            continue
        if title is None:
            continue
        listed = _PART_TASKS.match(line.strip())
        if tasks is None and listed:
            try:
                tasks = tuple(int(n) for n in re.split(r"[,\s]+", listed.group(1).strip()) if n)
            except ValueError:
                return None
            continue
        if tasks is not None:
            scope.append(line)
    if not close():
        return None
    covered = [n for part in parts for n in part.tasks]
    if len(parts) < 2 or any(not part.tasks for part in parts):
        return None
    if sorted(covered) != sorted(numbers) or len(set(covered)) != len(covered):
        return None
    return parts


def _mechanical_parts(tasks: list[PlanTask], issue_title: str, limits: SplitLimits) -> list[SplitPart]:
    groups: list[list[PlanTask]] = []
    for task in tasks:
        if groups:
            current = groups[-1]
            files = {path for t in current for path in t.files} | set(task.files)
            too_many_tasks = limits.max_tasks > 0 and len(current) + 1 > limits.max_tasks
            too_many_files = limits.max_files > 0 and len(files) > limits.max_files
            if not (too_many_tasks or too_many_files):
                current.append(task)
                continue
        groups.append([task])
    parts = []
    for n, group in enumerate(groups, start=1):
        numbers = ", ".join(str(t.number) for t in group)
        titles = "; ".join(t.title for t in group)
        parts.append(
            SplitPart(
                title=f"{issue_title} — parte {n}: {group[0].title}",
                scope=f"Tarefas {numbers} do plano: {titles}",
                tasks=tuple(t.number for t in group),
            )
        )
    return parts


def proposed_parts(plan: str, issue_title: str, limits: SplitLimits) -> list[SplitPart]:
    """Partes da seção do planejador, se válida; senão, agrupamento guloso das tarefas."""
    tasks = parse_tasks(plan)
    planner = _planner_parts(plan, [t.number for t in tasks])
    if planner is not None:
        return planner
    return _mechanical_parts(tasks, issue_title, limits)


def parse_split_answer(body: str) -> str | None:
    """Primeira palavra da resposta, sem caixa nem markdown: `dividir`, `seguir` ou None."""
    words = re.findall(r"[^\W\d_]+", body.lower())
    if words and words[0] in (DIVIDE, PROCEED):
        return words[0]
    return None


def sub_issue_id(parent_issue_id: str, number: int) -> str:
    """UUID v4 determinístico da parte `number` (o Linear exige v4): criar de novo não duplica."""
    digest = hashlib.sha256(f"split:{parent_issue_id}:{number}".encode()).digest()[:16]
    return str(uuid.UUID(bytes=digest, version=4))


def _limits_text(limits: SplitLimits) -> str:
    active = []
    if limits.max_tasks > 0:
        active.append(f"{limits.max_tasks} tarefas")
    if limits.max_files > 0:
        active.append(f"{limits.max_files} arquivos")
    return " ou ".join(active)


def split_question(
    identifier: str, size: PlanSize, limits: SplitLimits, parts: list[SplitPart]
) -> str:
    lines = [
        f"O plano de {identifier} tem {size.tasks} tarefas e {size.files} arquivos, acima do "
        f"limite de {_limits_text(limits)}. Uma PR desse tamanho encarece e piora a review.",
        "",
        f"Proponho dividir em {len(parts)} issues:",
        "",
    ]
    for n, part in enumerate(parts, start=1):
        tasks = ", ".join(str(t) for t in part.tasks)
        lines.append(f"{n}. **{part.title}** — {part.scope} (tarefas {tasks})")
    lines += [
        "",
        "Cada parte bloqueia a seguinte, então elas são planejadas e implementadas em sequência.",
        "",
        "Responda `dividir` para eu criar as sub-issues, ou `seguir` para implementar o plano "
        "inteiro nesta issue.",
    ]
    return "\n".join(lines)


def sub_issue_title(part: SplitPart) -> str:
    return part.title


def sub_issue_description(
    parent: PlanIssueInput, plan: str, part: SplitPart, number: int, total: int
) -> str:
    link = f"[{parent.identifier}]({parent.url})" if parent.url else parent.identifier
    sections = [
        f"Parte {number} de {total} da divisão de {link}: {parent.title}.",
        f"## Escopo\n\n{part.scope}",
    ]
    constraints = _section(plan, "Global Constraints")
    if constraints:
        sections.append(f"## Global Constraints\n\n{constraints}")
    by_number = {task.number: task for task in parse_tasks(plan)}
    texts = [by_number[n].text for n in part.tasks if n in by_number]
    if texts:
        sections.append("## Tarefas do plano original\n\n" + "\n\n".join(texts))
    return "\n\n".join(sections) + "\n"


def split_done_comment(identifier: str, subs: list[SubIssue], titles: list[str]) -> str:
    items = "\n".join(
        f"- [{sub.identifier}]({sub.url}) {title}" for sub, title in zip(subs, titles)
    )
    return (
        f"**software-factory dividiu {identifier} em {len(subs)} issues**\n"
        "\n"
        f"{items}\n"
        "\n"
        "Cada uma bloqueia a seguinte, então serão planejadas e implementadas em sequência. "
        f"O plano completo fica na branch `factory/{identifier}`.\n"
        "\n"
        f"{identifier} fica em In Planning como acompanhamento. **Não** a mova de volta para "
        "To Do: isso implementaria o plano inteiro nesta issue."
    )
