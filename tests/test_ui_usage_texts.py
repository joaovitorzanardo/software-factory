import unittest
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.reads import IssueRow
from software_factory.ui.usage_reads import UsageSession
from software_factory.ui.usage_texts import (
    STRAIGHT_PATH,
    drivers,
    money,
    notes,
    percent,
    stage_name,
    summary,
    with_drivers,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def us(
    key: str,
    issue: str,
    stage: str,
    cost: float | None,
    *,
    kind: str | None = None,
    activity: str | None = "x",
    round: int | None = None,
    tokens: TokenCounts = TokenCounts(1, 2, 3, 4),
) -> UsageSession:
    return UsageSession(
        key=key, issue_id=issue, stage=stage, activity=activity, kind=kind, round=round,
        provider="claude", recorded_at=NOW - timedelta(days=1), tokens=tokens, cost_usd=cost,
    )  # fmt: skip


def fixes(n: int, activity: str = "implement_fix", cost: float | None = 1.0) -> list[UsageSession]:
    return [us(f"f{i}", "a", "implement", cost, activity=activity) for i in range(n)]


def plan_only() -> list[UsageSession]:
    return [us("p", "a", "implement", 1.0, activity="implement_plan")]


def has(items: list[str], text: str) -> bool:
    return any(text in item for item in items)


class FormatTest(unittest.TestCase):
    def test_formatos(self) -> None:
        self.assertEqual(money(1234.5), "$1,234.50")
        self.assertEqual(percent(0.456), "46%")
        self.assertEqual(stage_name("implement"), "Implementation")
        self.assertEqual(stage_name("x"), "x")


class DriversTest(unittest.TestCase):
    def test_driver_fixes(self) -> None:
        self.assertEqual(drivers(fixes(5), 0, [])[0], "5 red-test fix attempts")
        self.assertEqual(drivers(fixes(1), 0, [])[0], "1 red-test fix attempt")
        self.assertFalse(has(drivers(plan_only(), 0, []), "red-test"))

    def test_driver_fix_por_kind(self) -> None:
        sessions = [us("k", "a", "implement", 1.0, activity=None, kind="fix")]
        self.assertEqual(drivers(sessions, 0, [])[0], "1 red-test fix attempt")

    def test_driver_rodadas(self) -> None:
        self.assertTrue(has(drivers(plan_only(), 3, []), "Review hit the 3-round limit"))
        self.assertTrue(has(drivers(plan_only(), 2, []), "2 review rounds"))
        self.assertEqual(drivers(plan_only(), 1, []), [STRAIGHT_PATH])

    def test_driver_review_fix(self) -> None:
        self.assertIn("2 review fixes", drivers(fixes(2, "implement_review_fix"), 0, []))
        self.assertIn("1 review fix", drivers(fixes(1, "implement_review_fix"), 0, []))

    def test_driver_merge_sensivel(self) -> None:
        text = "Sensitive file change needed confirmation before merge"
        self.assertIn(text, drivers(plan_only(), 0, ["sensitive_merge"]))
        self.assertNotIn(text, drivers(plan_only(), 0, ["decision"]))

    def test_driver_conflito(self) -> None:
        conflict = plan_only() + [us("c", "a", "implement", 1.0, activity="resolve_conflicts")]
        self.assertIn("Merge conflict resolved in a dedicated session", drivers(conflict, 0, []))
        self.assertIn(
            "Merge conflict needed a human answer", drivers(plan_only(), 0, ["merge_conflict"])
        )
        self.assertFalse(has(drivers(plan_only(), 0, []), "conflict"))

    def test_driver_limite_de_fix(self) -> None:
        self.assertIn(
            "Hit the 5-attempt fix limit and asked for help", drivers(plan_only(), 0, ["fix_limit"])
        )
        self.assertFalse(has(drivers(plan_only(), 0, []), "fix limit"))

    def test_driver_perguntas_comuns(self) -> None:
        self.assertIn(
            "2 questions waited on a human answer", drivers(plan_only(), 0, ["decision", None])
        )
        self.assertFalse(has(drivers(plan_only(), 0, ["sensitive_merge"]), "waited"))

    def test_driver_etapa_dominante(self) -> None:
        sessions = [
            us("p", "a", "plan", 1.0, activity="plan_issue"),
            us("i", "a", "implement", 9.0, activity="implement_plan"),
        ]
        self.assertEqual(
            drivers(sessions, 0, []), [STRAIGHT_PATH, "Implementation took 90% of the cost"]
        )
        self.assertFalse(has(drivers(plan_only(), 0, []), "took"))
        even = [
            us("i", "a", "implement", 5.0, activity="implement_plan"),
            us("r", "a", "review", 5.0, activity="review_lens"),
        ]
        self.assertFalse(has(drivers(even, 0, []), "took"))

    def test_driver_etapa_sem_custo_nao_conta(self) -> None:
        # Plan no Codex (custo desconhecido) + implement no Claude: só uma etapa com custo.
        sessions = [
            us("p", "a", "plan", None, activity="plan_issue"),
            us("i", "a", "implement", 9.0, activity="implement_plan"),
        ]
        self.assertFalse(has(drivers(sessions, 0, []), "took"))

    def test_driver_cache(self) -> None:
        low = [us("i", "a", "implement", 1.0, tokens=TokenCounts(8, 1, 1, 1))]
        self.assertIn("Low cache reuse (10% of input read from cache)", drivers(low, 0, []))
        high = [us("i", "a", "implement", 1.0, tokens=TokenCounts(1, 1, 1, 8))]
        self.assertFalse(has(drivers(high, 0, []), "cache"))

    def test_driver_caminho_direto(self) -> None:
        self.assertEqual(drivers(plan_only(), 1, [])[0], STRAIGHT_PATH)
        self.assertNotIn(STRAIGHT_PATH, drivers(plan_only() + fixes(1), 1, []))

    def test_driver_corta_em_dois(self) -> None:
        self.assertEqual(
            drivers(fixes(5), 3, ["sensitive_merge"]),
            ["5 red-test fix attempts", "Review hit the 3-round limit"],
        )

    def test_drivers_sem_custo(self) -> None:
        sessions = [us("p", "a", "plan", None, activity="plan_issue")] + fixes(2, cost=None)
        result = drivers(sessions, 0, [])
        self.assertIn("2 red-test fix attempts", result)
        self.assertFalse(has(result, "took"))

    def test_with_drivers(self) -> None:
        sessions = fixes(2) + [us("b1", "b", "implement", 1.0, activity="implement_plan")]
        rows = [{"issue_id": "a", "rounds": 0}, {"issue_id": "b", "rounds": 0}]
        result = with_drivers(rows, sessions, {"b": ["sensitive_merge"]})
        self.assertEqual(result[0]["drivers"], ["2 red-test fix attempts"])
        self.assertEqual(
            result[1]["drivers"],
            ["Sensitive file change needed confirmation before merge"],
        )
        self.assertNotIn("drivers", rows[0])


ISSUES = {
    "a": IssueRow("a", "PER-1", "A", project_id="p1", project_name="Atlas"),
    "b": IssueRow("b", "PER-2", "B", project_id="p2", project_name="Commerce"),
    "c": IssueRow("c", "PER-3", "C", project_id="p2", project_name="Commerce"),
}

FIX_LOOP = [
    us("a3", "a", "implement", 3.0, activity="implement_fix"),
    us("a4", "a", "implement", 2.0, activity="analyze_failure"),
]
SUMMARY_SESSIONS = [
    us("a1", "a", "plan", 1.0, activity="plan_issue"),
    us("a2", "a", "implement", 2.0, activity="implement_plan"),
    *FIX_LOOP,
    us("b1", "b", "review", 1.0, activity="review_lens"),
    us("c1", "c", "implement", 1.0, activity="implement_plan"),
]
CACHE_NOTE = (
    "Cache reads are most of the tokens but the cheapest kind, so stages are ranked by cost,"
    " not by token volume."
)


class SummaryTest(unittest.TestCase):
    def test_summary_completo(self) -> None:
        self.assertEqual(
            summary(SUMMARY_SESSIONS, ISSUES),
            "Implementation takes 80% of the estimated cost, and the red-test fix loop alone"
            " $5.00 (50%). Atlas is the most expensive project at 80%."
            " PER-1 cost $8.00, 8.0× the median issue.",
        )

    def test_summary_sem_fix_loop(self) -> None:
        sessions = [s for s in SUMMARY_SESSIONS if s not in FIX_LOOP]
        text = summary(sessions, ISSUES)
        self.assertTrue(text.startswith("Implementation takes 60% of the estimated cost. "), text)
        self.assertNotIn("fix loop", text)

    def test_summary_um_projeto(self) -> None:
        sessions = [s for s in SUMMARY_SESSIONS if s.issue_id != "a"]
        self.assertNotIn("most expensive project", summary(sessions, ISSUES))

    def test_summary_sem_outlier(self) -> None:
        sessions = [us(i, i, "implement", 1.0, activity="implement_plan") for i in "abc"]
        self.assertNotIn("the median issue", summary(sessions, ISSUES))

    def test_summary_issue_sem_backfill(self) -> None:
        sessions = [
            us("x1", "x", "implement", 9.0, activity="implement_plan"),
            us("b1", "b", "implement", 1.0, activity="implement_plan"),
            us("c1", "c", "implement", 1.0, activity="implement_plan"),
        ]
        text = summary(sessions, ISSUES)
        self.assertTrue(text.endswith("x cost $9.00, 9.0× the median issue."), text)
        self.assertNotIn("most expensive project", text)
        self.assertNotIn("None", text)

    def test_summary_vazio(self) -> None:
        self.assertIsNone(summary([], {}))

    def test_summary_sem_custo(self) -> None:
        sessions = [us("a1", "a", "implement", None), us("b1", "b", "review", None)]
        self.assertIsNone(summary(sessions, ISSUES))


class NotesTest(unittest.TestCase):
    def by_kind(self, fix: float, first: float | None) -> str | None:
        sessions = [
            us("f1", "a", "implement", fix / 2, activity="analyze_failure"),
            us("f2", "a", "implement", fix / 2, activity="implement_fix"),
        ]
        if first is not None:
            sessions.append(us("p", "a", "implement", first, activity="implement_plan"))
        return notes(sessions)["by_kind"]

    def test_nota_fix_loop(self) -> None:
        self.assertEqual(
            notes(SUMMARY_SESSIONS)["by_kind"],
            "Fix loop (analyze_failure + implement_fix) costs $5.00 across 2 sessions,"
            " more than the first implementation pass.",
        )
        self.assertTrue(
            self.by_kind(2.4, 3.0).endswith(", nearly as much as the first implementation pass.")
        )
        self.assertTrue(self.by_kind(1.5, 3.0).endswith(", 50% of the first implementation pass."))
        self.assertEqual(
            self.by_kind(1.5, None),
            "Fix loop (analyze_failure + implement_fix) costs $1.50 across 2 sessions.",
        )
        plain = [s for s in SUMMARY_SESSIONS if s not in FIX_LOOP]
        self.assertIsNone(notes(plain)["by_kind"])

    def test_nota_cache(self) -> None:
        heavy = [us("a", "a", "implement", 1.0, tokens=TokenCounts(1, 1, 1, 10))]
        self.assertEqual(notes(heavy)["token_mix"], CACHE_NOTE)
        light = [us("a", "a", "implement", 1.0, tokens=TokenCounts(1, 2, 3, 4))]
        self.assertIsNone(notes(light)["token_mix"])

    def test_notas_vazias(self) -> None:
        self.assertEqual(notes([]), {"by_kind": None, "token_mix": None})


if __name__ == "__main__":
    unittest.main()
