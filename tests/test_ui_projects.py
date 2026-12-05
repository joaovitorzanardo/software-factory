import unittest
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_usage import TokenCounts
from software_factory.ui.projects import cost_series, project_cards
from software_factory.ui.projects_reads import ProjectRow, SessionCost
from tests.test_ui_assemble import issue_run, item

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
START = NOW - timedelta(days=7)
END = NOW


def days_ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def cost(issue_id: str, when: datetime, value: float | None = 0.5, tokens: int = 100, stage="implement"):
    return SessionCost(issue_id, stage, when, TokenCounts(tokens, 0, 0, 0), value)


PROJECTS = {
    "p1": ProjectRow("p1", "Projeto X", "PER", None, "https://linear.app/x/project/p1", "o/r"),
    "p2": ProjectRow("p2", "Outro", "OUT"),
}


def cards(items, costs=(), merges=None, *, projects=PROJECTS, states=None, type_=None, q=None,
          temporal_available=True):
    return project_cards(
        projects, list(items), list(costs), merges or {}, start=START, end=END, now=NOW,
        states=states, type_=type_, q=q, temporal_available=temporal_available,
    )  # fmt: skip


def by_id(result: list[dict]) -> dict[str, dict]:
    return {card["id"]: card for card in result}


class CostSeriesTest(unittest.TestCase):
    def test_cost_series(self) -> None:
        costs = [
            cost("a", datetime(2026, 12, 5, 9, tzinfo=UTC), 0.5),
            cost("a", datetime(2026, 12, 5, 10, tzinfo=UTC), None),
            cost("a", datetime(2026, 12, 3, 10, tzinfo=UTC), None),
            cost("a", datetime(2026, 11, 20, 10, tzinfo=UTC), 9.0),
        ]
        series = cost_series(costs, {"a": "p1"}, NOW)["p1"]
        self.assertEqual([p["date"] for p in series][0], "2026-11-29")
        self.assertEqual(
            series,
            [
                {"date": "2026-11-29", "cost_usd": 0.0},
                {"date": "2026-11-30", "cost_usd": 0.0},
                {"date": "2026-12-01", "cost_usd": 0.0},
                {"date": "2026-12-02", "cost_usd": 0.0},
                {"date": "2026-12-03", "cost_usd": None},
                {"date": "2026-12-04", "cost_usd": 0.0},
                {"date": "2026-12-05", "cost_usd": 0.5},
            ],
        )


class ProjectCardsTest(unittest.TestCase):
    def test_tokens_do_periodo_e_ordem(self) -> None:
        items = [item("a", project_id="p1"), item("b", project_id="p2")]
        costs = [
            cost("a", days_ago(1), tokens=100),
            cost("b", days_ago(2), tokens=500, value=None),
            cost("b", days_ago(10), tokens=9000),
        ]
        result = cards(items, costs)
        self.assertEqual([c["id"] for c in result], ["p2", "p1"])
        self.assertEqual(result[0]["tokens"]["total"], 500)
        self.assertIsNone(result[0]["tokens"]["cost_usd"])
        self.assertEqual(result[1]["tokens"]["cost_usd"], 0.5)
        self.assertEqual(
            {k: result[1][k] for k in ("id", "name", "prefix", "url", "repo")},
            {"id": "p1", "name": "Projeto X", "prefix": "PER",
             "url": "https://linear.app/x/project/p1", "repo": "o/r"},
        )  # fmt: skip
        self.assertEqual(len(result[1]["cost_series"]), 7)

    def test_empate_pelo_nome(self) -> None:
        self.assertEqual([c["id"] for c in cards([])], ["p2", "p1"])  # "Outro" < "Projeto X"

    def test_execucoes_e_falhas(self) -> None:
        items = [
            item("a", project_id="p1", updated_at=days_ago(1)),
            item("b", [issue_run("b", status="failed", start=days_ago(2))], days_ago(2), project_id="p1"),
            item("c", project_id="p1", updated_at=days_ago(3)),
            item("d", project_id="p1", updated_at=days_ago(4)),
            item("e", [issue_run("e", status="failed", start=days_ago(9))], days_ago(9), project_id="p1"),
            item("f", [issue_run("f", status="failed", start=days_ago(10))], days_ago(10), project_id="p1"),
        ]
        card = by_id(cards(items, merges={"a": days_ago(1)}))["p1"]
        self.assertEqual(card["executions"], {"total": 4, "completed": 1})
        self.assertEqual(
            card["failures"], {"count": 1, "rate": 0.25, "previous_rate": 1.0, "trend": "down"}
        )

    def test_trend_sem_periodo_anterior(self) -> None:
        items = [item("b", [issue_run("b", status="failed", start=days_ago(2))], days_ago(2), project_id="p1")]
        card = by_id(cards(items))["p1"]
        self.assertEqual(
            card["failures"], {"count": 1, "rate": 1.0, "previous_rate": None, "trend": None}
        )

    def test_agora_ignora_periodo(self) -> None:
        running = item(
            "a", [issue_run("a", status="running", start=days_ago(20))], days_ago(20), project_id="p1"
        )
        queued = item("b", [issue_run("b", outcome="blocked", start=days_ago(1))], project_id="p1")
        asked = item("c", updated_at=days_ago(30), project_id="p1")
        asked.question = {"issue_id": "c", "created_at": days_ago(30).isoformat()}
        card = by_id(cards([running, queued, asked]))["p1"]
        self.assertEqual((card["running"], card["queued"], card["needs_you"]), (1, 1, True))
        self.assertFalse(by_id(cards([running]))["p1"]["needs_you"])

    def test_waiting_conta_como_running(self) -> None:
        waiting = item("a", [issue_run("a", status="running", waiting=True)], project_id="p1")
        self.assertEqual(by_id(cards([waiting]))["p1"]["running"], 1)

    def test_last_activity(self) -> None:
        items = [
            item("a", updated_at=days_ago(20), project_id="p1", identifier="PER-1", title="Velha"),
            item(
                "b", [issue_run("b", status="failed", start=days_ago(15))], days_ago(15),
                project_id="p1", identifier="PER-2", title="Nova",
            ),  # fmt: skip
        ]
        card = by_id(cards(items))["p1"]
        self.assertEqual(
            card["last_activity"],
            {"identifier": "PER-2", "title": "Nova", "state": "failed", "at": days_ago(15).isoformat()},
        )

    def test_filtro_q_e_tipo(self) -> None:
        self.assertEqual([c["id"] for c in cards([], q="pro")], ["p1"])
        items = [item("a", project_id="p1", type="feature"), item("b", project_id="p2", type="bug")]
        costs = [cost("a", days_ago(1)), cost("b", days_ago(1))]
        result = by_id(cards(items, costs, type_="bug"))
        self.assertEqual(result["p1"]["executions"], {"total": 0, "completed": 0})
        self.assertEqual(result["p1"]["tokens"]["total"], 0)
        self.assertIsNone(result["p1"]["last_activity"])
        self.assertEqual(result["p2"]["executions"]["total"], 1)
        self.assertEqual(result["p2"]["tokens"]["total"], 100)

    def test_filtro_estado(self) -> None:
        items = [
            item("a", [issue_run("a", status="running", waiting=True)], project_id="p1"),
            item("b", [issue_run("b", status="running")], project_id="p2"),
        ]
        self.assertEqual([c["id"] for c in cards(items, states=frozenset({"waiting"}))], ["p1"])

    def test_temporal_fora(self) -> None:
        items = [item("a", project_id="p1", updated_at=days_ago(1))]
        card = by_id(cards(items, merges={"a": days_ago(1)}, temporal_available=False))["p1"]
        self.assertIsNone(card["failures"])
        self.assertIsNone(card["running"])
        self.assertIsNone(card["queued"])
        self.assertEqual(card["executions"], {"total": 1, "completed": 1})

    def test_projeto_sem_issue(self) -> None:
        card = by_id(cards([item("x", project_id="p9"), item("y")]))["p1"]
        self.assertEqual(card["tokens"]["total"], 0)
        self.assertIsNone(card["tokens"]["cost_usd"])
        self.assertEqual(card["executions"], {"total": 0, "completed": 0})
        self.assertEqual(
            card["failures"], {"count": 0, "rate": None, "previous_rate": None, "trend": None}
        )
        self.assertEqual((card["running"], card["queued"], card["needs_you"]), (0, 0, False))
        self.assertIsNone(card["last_activity"])
        self.assertEqual([p["cost_usd"] for p in card["cost_series"]], [0.0] * 7)


if __name__ == "__main__":
    unittest.main()
