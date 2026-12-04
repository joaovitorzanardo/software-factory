import unittest

from software_factory.orchestration.budget import budget_label, budget_question, over_budget
from software_factory.orchestration.models import StageBudget, StageSpend


class OverBudgetTest(unittest.TestCase):
    def test_over_budget_by_cost(self) -> None:
        budget = StageBudget(implement_usd=2.0)
        self.assertTrue(over_budget(StageSpend(cost_usd=2.0), budget, "implement", 1))
        self.assertFalse(over_budget(StageSpend(cost_usd=1.99), budget, "implement", 1))

    def test_blocks_multiply_the_limit(self) -> None:
        budget = StageBudget(implement_usd=2.0)
        self.assertFalse(over_budget(StageSpend(cost_usd=3.5), budget, "implement", 2))
        self.assertTrue(over_budget(StageSpend(cost_usd=4.0), budget, "implement", 2))

    def test_over_budget_by_window_share_only(self) -> None:
        spend = StageSpend(cost_usd=0.0, share=0.5, share_provider="codex")
        self.assertTrue(over_budget(spend, StageBudget(window_share=0.5), "implement", 1))

    def test_disabled_budget_never_trips(self) -> None:
        self.assertFalse(over_budget(StageSpend(cost_usd=100, share=5), StageBudget(), "review", 1))
        self.assertFalse(StageBudget().enabled_for("review"))

    def test_usd_for_maps_stages(self) -> None:
        budget = StageBudget(1, 2, 5, 0.5)
        self.assertEqual(budget.usd_for("plan"), 1)
        self.assertEqual(budget.usd_for("implement"), 2)
        self.assertEqual(budget.usd_for("review"), 5)
        self.assertEqual(budget.usd_for("outra"), 0)


class BudgetTextTest(unittest.TestCase):
    SPEND = StageSpend(2.13, 0.41, "claude")
    BUDGET = StageBudget(implement_usd=2.0, window_share=0.5)

    def test_question_shows_spend_and_limits(self) -> None:
        text = budget_question(self.SPEND, self.BUDGET, "implement", 1, "In Progress")
        for part in ("US$ 2,13", "US$ 2,00", "41,0%", "50%", "Claude Code", "Implementação"):
            self.assertIn(part, text)
        self.assertIn("In Progress", text)

    def test_question_shows_next_block(self) -> None:
        text = budget_question(self.SPEND, self.BUDGET, "implement", 2, "In Progress")
        self.assertIn("US$ 6,00", text)

    def test_label_is_short(self) -> None:
        self.assertEqual(
            budget_label(self.SPEND, self.BUDGET, "implement"),
            "Orçamento da etapa de Implementação estourado (US$ 2,13 de US$ 2,00)",
        )
        self.assertEqual(
            budget_label(self.SPEND, StageBudget(window_share=0.5), "implement"),
            "Orçamento da etapa de Implementação estourado (41,0% da sessão do Claude Code)",
        )


if __name__ == "__main__":
    unittest.main()
