import unittest
import uuid

from software_factory.orchestration.models import PlanIssueInput, SplitLimits, SubIssue
from software_factory.orchestration.plan_split import (
    DIVIDE,
    PROCEED,
    PlanSize,
    exceeds,
    parse_split_answer,
    parse_tasks,
    plan_size,
    proposed_parts,
    split_done_comment,
    split_question,
    sub_issue_description,
    sub_issue_id,
)

PLAN = """# Plano

## Global Constraints

- Tudo em português.

---

### Task 1: Modelo

**Files:**
- Create: `src/a.py`
- Test: `tests/test_a.py`

Texto da tarefa um.

### Task 2: API

**Files:**
- Modify: `src/a.py`
- Modify: `src/b.py:10-20`

Texto da tarefa dois.

### Task 3: Tela

**Files:**
- Modify: `src/b.py`
- Create: `src/c.py:5`

Texto da tarefa três.
"""

SECTION = """
## Divisão proposta

### Parte 1: Modelo e API
Tarefas: 1, 2
Cria o modelo e expõe a API.

### Parte 2: Tela
Tarefas: 3
Monta a tela.
"""

PT_PLAN = """### Tarefa 1: Tudo

**Arquivos:**
- Criar: `x.py`
"""

ISSUE = PlanIssueInput("issue-1", "ENG-12", "Login", "desc", "https://linear.app/x/ENG-12")


def tasks_plan(*file_counts: int) -> str:
    blocks = []
    n_file = 0
    for number, count in enumerate(file_counts, start=1):
        lines = [f"### Task {number}: T{number}", "", "**Files:**"]
        for _ in range(count):
            n_file += 1
            lines.append(f"- Create: `f{n_file}.py`")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


class TestPlanSize(unittest.TestCase):
    def test_counts_tasks_and_distinct_files(self):
        self.assertEqual(plan_size(PLAN), PlanSize(tasks=3, files=4))

    def test_portuguese_headings(self):
        self.assertEqual(plan_size(PT_PLAN), PlanSize(1, 1))

    def test_plan_without_format_counts_zero(self):
        self.assertEqual(plan_size("# Plano\n\nfaça tudo"), PlanSize(0, 0))

    def test_task_files_strip_line_suffix(self):
        tasks = parse_tasks(PLAN)
        self.assertEqual(tasks[1].files, ("src/a.py", "src/b.py"))
        self.assertEqual(tasks[2].title, "Tela")

    def test_task_text_stops_at_next_section(self):
        last = parse_tasks(PLAN + SECTION)[-1]
        self.assertIn("Texto da tarefa três.", last.text)
        self.assertNotIn("Divisão proposta", last.text)
        self.assertNotIn("Parte 1", last.text)

    def test_exceeds_is_strict_and_zero_disables(self):
        self.assertFalse(exceeds(PlanSize(8, 20), SplitLimits(8, 20)))
        self.assertTrue(exceeds(PlanSize(9, 1), SplitLimits(8, 20)))
        self.assertTrue(exceeds(PlanSize(1, 21), SplitLimits(8, 20)))
        self.assertFalse(exceeds(PlanSize(99, 99), SplitLimits(0, 0)))
        self.assertTrue(exceeds(PlanSize(1, 99), SplitLimits(0, 20)))


FENCED_PLAN = """### Task 1: Docs

**Files:**
- Modify: `README.md`

```markdown
## Nova seção

### Task 9: exemplo
---
```

- Create: `docs/x.md`

Passo depois do bloco.

### Task 2: Código

- Create: `a.py`

```markdown
## Divisão proposta

### Parte 1: Exemplo
Tarefas: 1
Exemplo.
```

## Divisão proposta

### Parte 1: A
Tarefas: 1
Docs.

### Parte 2: B
Tarefas: 2
Código.
"""


class TestFences(unittest.TestCase):
    def test_headings_inside_fence_do_not_cut_task(self):
        first = parse_tasks(FENCED_PLAN)[0]
        self.assertIn("Passo depois do bloco.", first.text)
        self.assertEqual(first.files, ("README.md", "docs/x.md"))

    def test_fenced_task_heading_is_not_a_task(self):
        self.assertEqual(plan_size(FENCED_PLAN), PlanSize(tasks=2, files=3))

    def test_fenced_split_example_does_not_shadow_real_section(self):
        parts = proposed_parts(FENCED_PLAN, "X", SplitLimits(1, 0))
        self.assertEqual([p.title for p in parts], ["A", "B"])


class TestProposedParts(unittest.TestCase):
    def test_uses_planner_section(self):
        parts = proposed_parts(PLAN + SECTION, "Login", SplitLimits(2, 0))
        self.assertEqual([p.tasks for p in parts], [(1, 2), (3,)])
        self.assertEqual(parts[0].title, "Modelo e API")
        self.assertEqual(parts[0].scope, "Cria o modelo e expõe a API.")

    def test_invalid_section_falls_back(self):
        bad_sections = [
            SECTION.replace("Tarefas: 3", "Tarefas: 2, 3"),  # tarefa 2 em duas partes
            SECTION.replace("Tarefas: 3", "Tarefas: 3, 4"),  # tarefa 4 inexistente
            SECTION.replace("Tarefas: 1, 2", "Tarefas: 1"),  # tarefa 2 faltando
            "\n## Divisão proposta\n\n### Parte 1: Tudo\nTarefas: 1, 2, 3\nTudo.\n",  # 1 parte
        ]
        for section in bad_sections:
            with self.subTest(section=section):
                parts = proposed_parts(PLAN + section, "Login", SplitLimits(2, 0))
                self.assertEqual([p.tasks for p in parts], [(1, 2), (3,)])
                self.assertEqual(parts[0].title, "Login — parte 1: Modelo")
                self.assertEqual(parts[1].scope, "Tarefas 3 do plano: Tela")

    def test_fallback_respects_file_limit(self):
        parts = proposed_parts(tasks_plan(3, 3, 2), "X", SplitLimits(0, 5))
        self.assertEqual([p.tasks for p in parts], [(1,), (2, 3)])

    def test_fallback_counts_shared_files_once(self):
        # tarefas 1 e 2 tocam os mesmos arquivos: a união tem 2, cabe no limite de 2
        plan = PLAN.replace("- Test: `tests/test_a.py`", "- Modify: `src/b.py`")
        parts = proposed_parts(plan, "X", SplitLimits(0, 2))
        self.assertEqual([p.tasks for p in parts], [(1, 2), (3,)])

    def test_single_huge_task_gives_one_part(self):
        self.assertEqual(len(proposed_parts(tasks_plan(30), "X", SplitLimits(8, 20))), 1)


class TestAnswerAndIds(unittest.TestCase):
    def test_parse_answer(self):
        self.assertEqual(parse_split_answer("Dividir, por favor"), DIVIDE)
        self.assertEqual(parse_split_answer("  seguir"), PROCEED)
        self.assertEqual(parse_split_answer("**SEGUIR**"), PROCEED)
        self.assertIsNone(parse_split_answer("pode seguir"))
        self.assertIsNone(parse_split_answer(""))

    def test_sub_issue_id_is_deterministic_v4(self):
        self.assertEqual(sub_issue_id("i-1", 1), sub_issue_id("i-1", 1))
        self.assertNotEqual(sub_issue_id("i-1", 1), sub_issue_id("i-1", 2))
        self.assertNotEqual(sub_issue_id("i-1", 1), sub_issue_id("i-2", 1))
        self.assertEqual(uuid.UUID(sub_issue_id("i-1", 1)).version, 4)


class TestTexts(unittest.TestCase):
    def test_question_lists_parts_and_answers(self):
        parts = proposed_parts(PLAN + SECTION, "Login", SplitLimits(2, 0))
        text = split_question("ENG-12", PlanSize(9, 30), SplitLimits(8, 20), parts)
        for expected in ("Modelo e API", "Tela", "`dividir`", "`seguir`", "9 tarefas", "30 arquivos",
                         "(tarefas 1, 2)", "1. **Modelo e API**", "2. **Tela**"):
            self.assertIn(expected, text)

    def test_question_mentions_only_active_limits(self):
        parts = proposed_parts(PLAN + SECTION, "Login", SplitLimits(2, 0))
        text = split_question("ENG-12", PlanSize(3, 5), SplitLimits(2, 0), parts)
        self.assertIn("limite de 2 tarefas", text)
        self.assertNotIn("0 arquivos", text)

    def test_description_carries_scope_and_task_text(self):
        plan = PLAN + SECTION
        parts = proposed_parts(plan, "Login", SplitLimits(2, 0))
        text = sub_issue_description(ISSUE, plan, parts[0], 1, 2)
        self.assertIn("Parte 1 de 2", text)
        self.assertIn("[ENG-12](https://linear.app/x/ENG-12): Login", text)
        self.assertIn("## Escopo\n\nCria o modelo e expõe a API.", text)
        self.assertIn("## Global Constraints", text)
        self.assertIn("Tudo em português.", text)
        self.assertIn("Texto da tarefa um.", text)
        self.assertIn("Texto da tarefa dois.", text)
        self.assertNotIn("Texto da tarefa três.", text)

    def test_description_without_constraints_section(self):
        plan = tasks_plan(1, 1)
        parts = proposed_parts(plan, "X", SplitLimits(1, 0))
        text = sub_issue_description(ISSUE, plan, parts[1], 2, 2)
        self.assertNotIn("Global Constraints", text)
        self.assertIn("### Task 2: T2", text)

    def test_done_comment_lists_subs(self):
        subs = [
            SubIssue("a", "ENG-13", "https://linear.app/x/ENG-13", "Backlog"),
            SubIssue("b", "ENG-14", "https://linear.app/x/ENG-14", "Backlog"),
        ]
        text = split_done_comment("ENG-12", subs, ["Modelo e API", "Tela"])
        self.assertIn("**software-factory dividiu ENG-12 em 2 issues**", text)
        self.assertIn("- [ENG-13](https://linear.app/x/ENG-13) Modelo e API", text)
        self.assertIn("- [ENG-14](https://linear.app/x/ENG-14) Tela", text)
        self.assertIn("factory/ENG-12", text)
        self.assertIn("To Do", text)


if __name__ == "__main__":
    unittest.main()
