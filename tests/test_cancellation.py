import unittest

from software_factory.orchestration.cancellation import render_cancel_comment
from software_factory.orchestration.models import RollbackResult


class TestRenderCancelComment(unittest.TestCase):
    def test_full(self) -> None:
        body = render_cancel_comment(
            "PER-1",
            ["plan-issue-1", "implement-issue-1"],
            RollbackResult(closed_pull="https://github.com/o/r/pull/3", branch_deleted=True),
            "",
        )
        assert body is not None
        self.assertIn("**software-factory cancelou a execução de PER-1.**", body)
        self.assertIn("- Etapas interrompidas: Planejamento, Implementação", body)
        self.assertIn("- PR fechada: https://github.com/o/r/pull/3", body)
        self.assertIn("- Branch `factory/PER-1` apagada.", body)
        self.assertNotIn("Não limpei", body)

    def test_review_and_unknown_ids(self) -> None:
        body = render_cancel_comment("PER-1", ["review-issue-1", "outro-1"], None, "")
        assert body is not None
        self.assertIn("- Etapas interrompidas: Review, outro-1", body)

    def test_merged_warns_not_reverted(self) -> None:
        body = render_cancel_comment(
            "PER-1", [], RollbackResult(merged_pull="https://github.com/o/r/pull/3"), ""
        )
        assert body is not None
        self.assertIn("**não** foi revertida", body)
        self.assertIn("Nenhuma etapa estava rodando.", body)

    def test_nothing_returns_none(self) -> None:
        self.assertIsNone(render_cancel_comment("PER-1", [], None, ""))
        self.assertIsNone(render_cancel_comment("PER-1", [], RollbackResult(), ""))

    def test_problem_with_stopped(self) -> None:
        body = render_cancel_comment("PER-1", ["plan-issue-1"], None, "sem projeto")
        assert body is not None
        self.assertIn("- Etapas interrompidas: Planejamento", body)
        self.assertIn("- Não limpei o repo: sem projeto", body)
