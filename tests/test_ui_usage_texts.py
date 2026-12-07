import unittest
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.usage_reads import UsageSession
from software_factory.ui.usage_texts import (
    STRAIGHT_PATH,
    drivers,
    money,
    percent,
    stage_name,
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


if __name__ == "__main__":
    unittest.main()
