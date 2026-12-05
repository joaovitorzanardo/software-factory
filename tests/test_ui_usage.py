import unittest
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.assemble import parse_period
from software_factory.ui.reads import IssueRow
from software_factory.ui.usage import (
    DEFAULT_PERIOD,
    UNKNOWN_KIND,
    UsageFilter,
    apply_filter,
    by_kind,
    by_project,
    cards,
    issue_matches,
    issue_rows,
    options,
    resolve_period,
    session_kind,
    token_mix,
)
from software_factory.ui.usage_reads import UsageSession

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


ISSUES = {
    "a": IssueRow(
        "a", "PER-1", "A", project_id="p1", project_name="Proj", type="feature",
        epic_identifier="PER-100", epic_title="Épico",
    ),  # fmt: skip
    "b": IssueRow("b", "PER-2", "B", project_id="p2", project_name="Outro", type="bug"),
}

SESSIONS = [
    us("a1", "a", "plan", 1.0, kind="plan"),
    us("a2", "a", "implement", 2.0, kind="implement"),
    us("a3", "a", "implement", 1.0, activity="implement_fix"),
    us("b1", "b", "review", 0.5, kind="lens_security", round=1),
    us("b2", "b", "review", None, activity=None, round=3),
    us("c1", "c", "implement", 0.5, kind="implement"),
]


class PeriodTest(unittest.TestCase):
    def test_resolve_period_30d(self) -> None:
        self.assertEqual(DEFAULT_PERIOD, "30d")
        self.assertEqual(resolve_period("30d", None, None, NOW), (NOW - timedelta(days=30), NOW))
        self.assertEqual(
            resolve_period("week", None, None, NOW), parse_period("week", None, None, NOW)
        )
        with self.assertRaises(ValueError):
            resolve_period("xyz", None, None, NOW)
        with self.assertRaises(ValueError):
            resolve_period("range", None, None, NOW)


class FilterTest(unittest.TestCase):
    def keys(self, f: UsageFilter) -> list[str]:
        return [s.key for s in apply_filter(SESSIONS, ISSUES, f)]

    def test_filtro_sem_metadado(self) -> None:
        self.assertEqual(len(self.keys(UsageFilter())), 6)
        self.assertEqual(self.keys(UsageFilter(project="p1")), ["a1", "a2", "a3"])
        self.assertEqual(self.keys(UsageFilter(type="FEATURE")), ["a1", "a2", "a3"])
        self.assertEqual(self.keys(UsageFilter(epic="per-100")), ["a1", "a2", "a3"])
        self.assertEqual(self.keys(UsageFilter(type="bug")), ["b1", "b2"])

    def test_issue_matches(self) -> None:
        self.assertFalse(UsageFilter().active)
        self.assertTrue(UsageFilter(epic="x").active)
        self.assertTrue(issue_matches(None, UsageFilter()))
        self.assertFalse(issue_matches(None, UsageFilter(project="p1")))
        # Issue sem linha em `issues` (como o `load_issues` devolve): título `None`.
        self.assertFalse(issue_matches(IssueRow("c", "c"), UsageFilter(type="bug")))

    def test_session_kind_fallback(self) -> None:
        self.assertEqual(session_kind(SESSIONS[1]), "implement")
        self.assertEqual(session_kind(SESSIONS[2]), "implement_fix")
        self.assertEqual(session_kind(SESSIONS[4]), UNKNOWN_KIND)
        self.assertEqual(UNKNOWN_KIND, "unknown")


class CardsTest(unittest.TestCase):
    def test_cards(self) -> None:
        window = {"utilization": 0.5, "resets_at": None, "alert": False}
        result = cards(SESSIONS, ISSUES, UsageFilter(), {"a", "b"}, {"a": 6.0, "b": None}, window)
        self.assertEqual(result["cost"]["cost_usd"], 5.0)
        self.assertEqual(result["cost"]["total"], 60)
        self.assertEqual(result["cost_per_merged_issue"], {"cost_usd": 3.0, "merged": 2})
        stats = result["cost_per_issue"]
        self.assertEqual((stats["median_usd"], stats["issues"]), (0.5, 3))
        self.assertAlmostEqual(stats["mean_usd"], 5 / 3)
        self.assertEqual(result["window"], window)

        bug = UsageFilter(type="bug")
        filtered = apply_filter(SESSIONS, ISSUES, bug)
        result = cards(filtered, ISSUES, bug, {"a", "b"}, {"a": 6.0, "b": None}, None)
        self.assertEqual(result["cost_per_merged_issue"], {"cost_usd": None, "merged": 1})

    def test_cards_vazio(self) -> None:
        result = cards([], {}, UsageFilter(), set(), {}, None)
        self.assertIsNone(result["cost"]["cost_usd"])
        self.assertEqual(result["cost_per_merged_issue"], {"cost_usd": None, "merged": 0})
        self.assertEqual(
            result["cost_per_issue"], {"median_usd": None, "mean_usd": None, "issues": 0}
        )
        self.assertIsNone(result["window"])


class BreakdownTest(unittest.TestCase):
    def test_by_project(self) -> None:
        result = by_project(SESSIONS, ISSUES)
        self.assertEqual(
            [(r["project"], r["cost"]["cost_usd"], r["share"]) for r in result],
            [
                ({"id": "p1", "name": "Proj"}, 4.0, 0.8),
                ({"id": "p2", "name": "Outro"}, 0.5, 0.1),
                (None, 0.5, 0.1),
            ],
        )
        self.assertEqual(list(result[0]["stages"]), ["plan", "implement"])
        self.assertEqual(result[0]["stages"]["implement"]["cost_usd"], 3.0)

    def test_by_project_sem_custo(self) -> None:
        result = by_project([us("b2", "b", "review", None)], ISSUES)
        self.assertEqual((result[0]["cost"]["cost_usd"], result[0]["share"]), (None, None))

    def test_by_kind(self) -> None:
        items = by_kind(SESSIONS)
        result = {item["stage"]: item for item in items}
        self.assertEqual([item["stage"] for item in items], ["plan", "implement", "review"])
        implement = result["implement"]
        self.assertEqual((implement["cost"]["cost_usd"], implement["sessions"]), (3.5, 3))
        self.assertEqual(
            [(k["kind"], k["cost"]["cost_usd"], k["sessions"]) for k in implement["kinds"]],
            [("implement", 2.5, 2), ("implement_fix", 1.0, 1)],
        )
        self.assertEqual(
            [(k["kind"], k["cost"]["cost_usd"], k["sessions"]) for k in result["review"]["kinds"]],
            [("lens_security", 0.5, 1), ("unknown", None, 1)],
        )

    def test_token_mix(self) -> None:
        result = {item["stage"]: item for item in token_mix(SESSIONS)}
        self.assertEqual(result["review"]["cost_per_session_usd"], 0.25)
        self.assertEqual(result["review"]["sessions"], 2)
        self.assertEqual(result["review"]["tokens"]["total"], 20)
        only_none = token_mix([us("x", "b", "plan", None)])
        self.assertIsNone(only_none[0]["cost_per_session_usd"])

    def test_options(self) -> None:
        self.assertEqual(
            options(SESSIONS, ISSUES),
            {
                "projects": [{"id": "p2", "name": "Outro"}, {"id": "p1", "name": "Proj"}],
                "types": ["bug", "feature"],
                "epics": [{"identifier": "PER-100", "title": "Épico"}],
            },
        )


class IssueRowsTest(unittest.TestCase):
    def test_issue_rows(self) -> None:
        rows = issue_rows(SESSIONS, ISSUES, None, {"b": 2})
        self.assertEqual([r["identifier"] for r in rows], ["PER-1", "PER-2", "c"])
        first, second, third = rows
        self.assertEqual(first["median_multiple"], 8.0)
        self.assertEqual(first["fixes"], 1)
        self.assertEqual(first["sessions"], 3)
        self.assertEqual(first["project"], {"id": "p1", "name": "Proj"})
        self.assertEqual((first["title"], first["type"], first["issue_id"]), ("A", "feature", "a"))
        self.assertEqual(first["cost"]["cost_usd"], 4.0)
        self.assertEqual(list(first["stages"]), ["plan", "implement"])
        self.assertEqual(first["questions"], 0)
        self.assertEqual(second["rounds"], 3)
        self.assertEqual(second["questions"], 2)
        self.assertIsNone(third["project"])
        self.assertEqual(third["identifier"], "c")
        self.assertEqual(third["rounds"], 0)
        rows = issue_rows(SESSIONS, ISSUES, {"b": 1}, {})
        self.assertEqual(rows[1]["rounds"], 1)
        self.assertEqual(rows[0]["rounds"], 0)

    def test_issue_rows_custo_none(self) -> None:
        sessions = [*SESSIONS, us("d1", "d", "plan", None)]
        rows = issue_rows(sessions, ISSUES, None, {})
        self.assertEqual(rows[-1]["identifier"], "d")
        self.assertIsNone(rows[-1]["median_multiple"])
        self.assertIsNone(rows[-1]["cost"]["cost_usd"])


if __name__ == "__main__":
    unittest.main()
