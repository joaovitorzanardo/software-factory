import unittest
from datetime import datetime, timedelta, timezone

from software_factory.orchestration.issue_view import StageExecution, derive_issue_view
from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.ui import state_texts

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
START = NOW - timedelta(hours=2)


def view_of(stage: str, status: str = "completed", **kwargs):
    kwargs.setdefault("published", True)
    if status != "running":
        kwargs.setdefault("closed_at", START + timedelta(hours=1))
    return derive_issue_view([StageExecution(stage=stage, status=status, started_at=START, **kwargs)], NOW)


class ReasonTextTest(unittest.TestCase):
    def test_tabela(self):
        files = ["CLAUDE.md", ".factory.toml"]
        cases = [
            ("decision", "plan", files, "main", "The analysis needs a decision"),
            ("fix_limit", "review", [], "main", f"{MAX_REVIEW_ROUNDS} review rounds without approval"),
            ("fix_limit", "implement", [], "main", "Fix attempts without green tests"),
            ("fix_limit", None, [], None, "Fix attempts without green tests"),
            ("sensitive_merge", "review", files, "main", "Approve merge: changes CLAUDE.md, .factory.toml"),
            ("sensitive_merge", "review", [], "main", "Approve merge: changes sensitive files"),
            ("merge_conflict", "review", [], "main", "PR can't be merged: conflicts with main"),
            ("merge_conflict", "review", [], None, "PR can't be merged: conflicts with the base branch"),
            ("merge_blocked", "review", [], "main", "PR can't be merged: blocked on GitHub"),
            ("blocked", "implement", [], "main", "The fix is stuck and needs your direction"),
            ("budget", "plan", [], "main", "Token budget reached for this stage"),
            ("interrupted", "plan", [], "main", "Sessions keep getting interrupted"),
            ("split", "plan", [], "main", "The issue is too big: confirm the split"),
            (None, "plan", [], "main", None),
            ("outra", "plan", [], "main", None),
        ]
        for reason, stage, fs, branch, expected in cases:
            with self.subTest(reason=reason, stage=stage, files=fs, branch=branch):
                self.assertEqual(
                    state_texts.reason_text(reason, stage=stage, files=fs, default_branch=branch),
                    expected,
                )


class ActivityTextTest(unittest.TestCase):
    def test_frases(self):
        cases = [
            ("implement_plan", "claude", "Claude is implementing the plan (implement_plan)."),
            ("implement_plan", None, "The factory is implementing the plan (implement_plan)."),
            ("implement_plan", "outro", "The factory is implementing the plan (implement_plan)."),
            ("generate_plan", "codex", "Codex is writing the plan (generate_plan)."),
            ("implement_fix", "claude", "Claude is fixing the failing tests (implement_fix)."),
            ("analyze_failure", "claude", "Claude is analyzing the test failure (analyze_failure)."),
            ("review_pull", "claude", "Claude is reviewing the pull request (review_pull)."),
            ("implement_review_fix", "claude", "Claude is addressing the review findings (implement_review_fix)."),
            ("resolve_conflicts", "claude", "Claude is resolving merge conflicts (resolve_conflicts)."),
            ("run_tests", "codex", "Running the tests (run_tests)."),
            (
                "interruption_wait",
                "claude",
                "Waiting for the provider to be available again (interruption_wait).",
            ),
            ("nova_coisa", "claude", "Claude is working (nova_coisa)."),
        ]
        for activity, provider, expected in cases:
            with self.subTest(activity=activity, provider=provider):
                view = view_of("implement", "running", activity=activity)
                self.assertEqual(state_texts.activity_text(view, provider), expected)

    def test_fora_de_running(self):
        waiting = view_of("implement", "running", activity="implement_plan", waiting=True)
        self.assertIsNone(state_texts.activity_text(waiting, "claude"))
        self.assertIsNone(state_texts.activity_text(view_of("implement", "running"), "claude"))
        self.assertIsNone(state_texts.activity_text(None, "claude"))


class OutcomeTextTest(unittest.TestCase):
    def outcome(self, view, branch="main", method=None, pr=None, blocked=()):
        return state_texts.outcome_text(
            view, default_branch=branch, merge_method=method, pr_number=pr, blocked_by=blocked
        )

    def test_merged(self):
        merged = view_of("review", outcome="merged")
        self.assertEqual(self.outcome(merged, method="squash", pr=142), "Squash merged into main · PR #142.")
        self.assertEqual(self.outcome(merged, method="rebase", pr=142), "Rebase merged into main · PR #142.")
        self.assertEqual(self.outcome(merged, method="merge", pr=142), "Merged into main · PR #142.")
        self.assertEqual(self.outcome(merged, branch=None), "Merged.")
        self.assertEqual(self.outcome(merged, method="squash", branch=None), "Squash merged.")
        self.assertEqual(self.outcome(merged, pr=7, branch=None), "Merged · PR #7.")

    def test_delivered(self):
        self.assertEqual(
            self.outcome(view_of("review", outcome="delivered")),
            "Already delivered; nothing left to merge.",
        )

    def test_stopped(self):
        self.assertEqual(self.outcome(view_of("plan", outcome="paused")), "The issue was paused in Linear.")
        canceled = "The issue was canceled; the branch and PR were undone."
        self.assertEqual(self.outcome(view_of("plan", outcome="canceled")), canceled)
        self.assertEqual(self.outcome(view_of("plan", "canceled")), canceled)
        self.assertEqual(self.outcome(view_of("implement", outcome="stopped")), "The run was stopped.")
        self.assertEqual(self.outcome(view_of("implement", "terminated")), "The run was stopped.")

    def test_queued(self):
        queued = view_of("plan", outcome="blocked")
        cases = [
            (("ATL-131",), "Waiting for ATL-131 to be done."),
            (("ATL-131", "ATL-132"), "Waiting for ATL-131 and ATL-132 to be done."),
            (("A", "B", "C"), "Waiting for A, B and C to be done."),
            ((), "Waiting for its blocking issues to be done."),
        ]
        for blocked, expected in cases:
            with self.subTest(blocked=blocked):
                self.assertEqual(self.outcome(queued, blocked=blocked), expected)

    def test_outros_estados(self):
        self.assertIsNone(self.outcome(view_of("implement", "running", activity="x")))
        self.assertIsNone(self.outcome(view_of("implement", "failed")))
        self.assertIsNone(self.outcome(None))


class ResumeHintTest(unittest.TestCase):
    def test_dicas(self):
        cases = [
            (view_of("plan", outcome="paused"), "Move it back to To Do to resume from the last checkpoint."),
            (view_of("implement", outcome="canceled"), "Move it back to To Do to start over."),
            (
                view_of("implement", outcome="stopped"),
                "Move it back to In Progress to resume from the last checkpoint.",
            ),
            (view_of("plan", outcome="blocked"), "Planning starts automatically when it is."),
            (view_of("implement", "running", activity="implement_plan"), None),
            (view_of("implement", "failed"), None),
            (None, None),
        ]
        for view, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(state_texts.resume_hint(view), expected)


if __name__ == "__main__":
    unittest.main()


class WindowTextTest(unittest.TestCase):
    def test_textos(self):
        self.assertEqual(state_texts.window_text("claude", 0.032), "Used 3.2% of Claude's 5-hour window")
        self.assertEqual(state_texts.window_text("codex", 0.0004), "Used <0.1% of Codex's 5-hour window")
        self.assertEqual(state_texts.window_text("claude", 0.0), "Used 0.0% of Claude's 5-hour window")
        self.assertIsNone(state_texts.window_text("claude", None))
