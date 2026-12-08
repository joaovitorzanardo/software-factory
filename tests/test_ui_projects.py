import unittest
from datetime import UTC, datetime, timedelta

from software_factory.orchestration.token_usage import IssueUsage, StageUsage, TokenCounts
from software_factory.ui.assemble import row_json, stages_json
from software_factory.ui.projects import cost_series, project_cards, project_detail
from software_factory.ui.reads import UsageRow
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

    def test_descricao_e_custo_7d(self) -> None:
        projects = {
            "p1": ProjectRow("p1", "Projeto X", "PER", "Sobre"),
            "p2": ProjectRow("p2", "Outro", "OUT"),
            "p3": ProjectRow("p3", "Sem custo", "SC"),
        }
        items = [item("a", project_id="p1"), item("c", project_id="p3")]
        costs = [
            cost("a", days_ago(1), 1.0),
            cost("a", days_ago(3), 2.5),
            cost("a", days_ago(30), 9.0),
            cost("c", days_ago(1), None),
        ]
        result = by_id(cards(items, costs, projects=projects))
        self.assertEqual(result["p1"]["description"], "Sobre")
        self.assertEqual(result["p1"]["cost_7d_usd"], 3.5)
        self.assertIsNone(result["p2"]["description"])
        self.assertEqual(result["p2"]["cost_7d_usd"], 0.0)
        self.assertIsNone(result["p3"]["cost_7d_usd"])


def stage_usage(value: float | None) -> StageUsage:
    return StageUsage(TokenCounts(1, 0, 0, 0), value, ("claude",), (), 1, False)


def usage(**stages: float | None) -> UsageRow:
    by_stage = {stage: stage_usage(value) for stage, value in stages.items()}
    known = [value for value in stages.values() if value is not None]
    total = stage_usage(sum(known) if known else None)
    return UsageRow(IssueUsage(by_stage, total), {"claude": len(stages)}, 0, {}, None)


DETAIL_PROJECT = ProjectRow(
    "p1", "Projeto X", "PER", "Descrição", "https://linear.app/x/project/p1", "o/r", "main",
    "make test", ("bug", "feature"),
)  # fmt: skip


def detail(items=(), merges=None, first_tests=None, answers=None, project=DETAIL_PROJECT,
           temporal_available=True):
    return project_detail(
        project, list(items), merges or {}, first_tests or {}, answers or {},
        start=START, end=END, now=NOW, temporal_available=temporal_available,
    )  # fmt: skip


class ProjectDetailTest(unittest.TestCase):
    def test_vazio(self) -> None:
        result = detail()
        self.assertTrue(result["empty"])
        self.assertEqual(
            result["header"],
            {
                "id": "p1", "name": "Projeto X", "prefix": "PER",
                "url": "https://linear.app/x/project/p1", "repo": "o/r", "default_branch": "main",
                "done": {"merged": 0, "since": None}, "running": 0,
                "repo_url": "https://github.com/o/r",
            },
        )  # fmt: skip
        for key in ("performance", "where_time_and_money_go", "about", "recent"):
            self.assertIsNone(result[key], key)
        self.assertNotIn("up_next", result)

    def test_cabecalho(self) -> None:
        items = [
            item("a", started_at="2026-10-01T00:00:00+00:00", project_id="p1"),
            item("b", started_at="2026-11-01T00:00:00+00:00", project_id="p1"),
        ]
        result = detail(items, merges={"a": NOW - timedelta(days=365)})
        self.assertFalse(result["empty"])
        self.assertEqual(
            result["header"]["done"], {"merged": 1, "since": "2026-10-01T00:00:00+00:00"}
        )
        self.assertEqual(result["header"]["repo_url"], "https://github.com/o/r")
        self.assertEqual(result["header"]["running"], 0)

    def test_cabecalho_running(self) -> None:
        items = [
            item("a", [issue_run("a", status="running")], project_id="p1"),
            item("b", [issue_run("b", status="running", waiting=True)], project_id="p1"),
            item("c", [issue_run("c")], project_id="p1"),
        ]
        self.assertEqual(detail(items)["header"]["running"], 2)
        bare = detail(items, project=ProjectRow("p1", "P"))["header"]
        self.assertIsNone(bare["repo_url"])

    def test_cabecalho_temporal_fora(self) -> None:
        items = [item("a", [issue_run("a", status="running")], project_id="p1")]
        self.assertIsNone(detail(items, temporal_available=False)["header"]["running"])
        self.assertIsNone(detail(temporal_available=False)["header"]["running"])

    def test_desempenho(self) -> None:
        a = item("a", started_at=days_ago(3).isoformat(), project_id="p1")
        a.usage = usage(implement=2.0)
        b = item("b", started_at=days_ago(6).isoformat(), project_id="p1")
        b.usage = usage(implement=None)
        c = item("c", started_at=days_ago(12).isoformat(), project_id="p1")
        c.usage = usage(implement=5.0)
        merges = {"a": days_ago(1), "b": days_ago(2), "c": days_ago(10)}
        perf = detail([a, b, c], merges, {"a": "passed", "b": "failed", "c": "passed"})["performance"]
        self.assertEqual(perf["merged"], {"current": 2, "previous": 1})
        self.assertEqual(perf["cycle_time_median_s"]["current"], 3 * 86400.0)
        self.assertEqual(perf["cycle_time_median_s"]["previous"], 2 * 86400.0)
        self.assertEqual(perf["first_pass_green"], {"current": 0.5, "previous": 1.0})
        self.assertEqual(perf["cost_per_merged_usd"], {"current": 2.0, "previous": 5.0})

    def test_ciclo_sem_started_at_usa_primeiro_run(self) -> None:
        runs = [
            issue_run("a", stage="implement", start=days_ago(3)),
            issue_run("a", stage="plan", start=days_ago(6)),
        ]
        a = item("a", runs, project_id="p1")
        perf = detail([a], {"a": days_ago(1)})["performance"]
        self.assertEqual(perf["cycle_time_median_s"]["current"], 5 * 86400.0)
        perf = detail([item("b", project_id="p1")], {"b": days_ago(1)})["performance"]
        self.assertIsNone(perf["cycle_time_median_s"]["current"])
        self.assertIsNone(perf["cycle_time_median_s"]["previous"])

    def test_first_pass_sem_teste(self) -> None:
        perf = detail([item("a", project_id="p1")], {"a": days_ago(1)})["performance"]
        self.assertIsNone(perf["first_pass_green"]["current"])
        self.assertIsNone(perf["cost_per_merged_usd"]["current"])

    def test_intervencoes(self) -> None:
        items = [item("a", project_id="p1"), item("b", project_id="p1")]
        answers = {"a": [days_ago(1)], "b": [days_ago(9)], "z": [days_ago(1)]}
        perf = detail(items, answers=answers)["performance"]
        self.assertEqual(perf["human_interventions"], {"current": 1, "previous": 1})
        self.assertEqual(perf["merged"], {"current": 0, "previous": 0})

    def test_onde_vai_o_tempo(self) -> None:
        a = item("a", [issue_run("a", start=days_ago(3), close=days_ago(3) + timedelta(hours=1))],
                 project_id="p1")  # fmt: skip
        a.usage = usage(plan=1.0, implement=1.0)
        b = item("b", [issue_run("b", start=days_ago(4), close=days_ago(4) + timedelta(hours=3))],
                 project_id="p1")  # fmt: skip
        b.usage = usage(plan=1.0, implement=3.0)
        rows = detail([a, b], {"a": days_ago(1), "b": days_ago(1)})["where_time_and_money_go"]
        self.assertEqual([row["stage"] for row in rows], ["plan", "implement", "review"])
        by_stage = {row["stage"]: row for row in rows}
        self.assertEqual(by_stage["implement"]["time_median_s"], 7200.0)
        self.assertEqual(by_stage["implement"]["cost_median_usd"], 2.0)
        self.assertAlmostEqual(by_stage["implement"]["cost_share"], 4 / 6)
        self.assertAlmostEqual(by_stage["plan"]["cost_share"], 2 / 6)
        self.assertIsNone(by_stage["plan"]["time_median_s"])
        self.assertEqual(
            by_stage["review"],
            {"stage": "review", "time_median_s": None, "cost_median_usd": None, "cost_share": 0.0},
        )

    def test_onde_vai_o_tempo_run_aberto(self) -> None:
        a = item("a", [issue_run("a", status="running", start=NOW - timedelta(hours=2))],
                 project_id="p1")  # fmt: skip
        rows = detail([a], {"a": days_ago(1)})["where_time_and_money_go"]
        self.assertEqual(rows[1]["time_median_s"], 7200.0)
        self.assertIsNone(rows[1]["cost_share"])

    def test_about(self) -> None:
        about = detail([item("a", project_id="p1")])["about"]
        self.assertEqual(
            about,
            {
                "description": "Descrição",
                "links": {"linear": "https://linear.app/x/project/p1", "repo": "https://github.com/o/r"},
                "test_command": "make test",
                "labels": ["bug", "feature"],
            },
        )
        bare = detail([item("a", project_id="p1")], project=ProjectRow("p1", "P"))["about"]
        self.assertEqual(bare["links"], {"linear": None, "repo": None})
        self.assertEqual(bare["labels"], [])

    def test_recentes(self) -> None:
        items = [item(f"i{n}", updated_at=days_ago(n), project_id="p1") for n in range(12)]
        recent = detail(items)["recent"]
        self.assertEqual(len(recent), 10)
        self.assertEqual(recent[0], {**row_json(items[0], NOW), "stages": stages_json(None)})
        for row in recent:
            self.assertEqual(set(row["stages"]), {"plan", "implement", "review"})
            for stage in row["stages"].values():
                self.assertEqual(set(stage), {"tokens", "round"})
        self.assertEqual([r["issue_id"] for r in recent], [f"i{n}" for n in range(10)])


if __name__ == "__main__":
    unittest.main()
