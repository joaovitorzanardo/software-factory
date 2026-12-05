import asyncio
import unittest
from datetime import UTC, datetime, timedelta

from temporalio.client import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode

from software_factory.ui.temporal_reads import (
    STAGE_WORKFLOW_TYPES,
    TemporalUnavailable,
    list_issue_runs,
    runs_for_issue,
    runs_for_issues,
)
from tests.ui_fixtures import FakeVisibilityClient, fake_execution

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
SINCE = NOW - timedelta(days=7)
RUNNING = WorkflowExecutionStatus.RUNNING


def run(coro):
    return asyncio.run(coro)


class ListIssueRunsTest(unittest.TestCase):
    def test_agrupa_por_issue_e_ordena(self) -> None:
        client = FakeVisibilityClient(
            [
                fake_execution("implement-issue-a", "r2", RUNNING, NOW - timedelta(hours=1), stage="implement"),
                fake_execution("plan-issue-a", "r1", start=NOW - timedelta(hours=3), close=NOW - timedelta(hours=2)),
                fake_execution("plan-issue-b", "r3", start=NOW - timedelta(hours=5), close=NOW - timedelta(hours=4)),
            ]
        )
        listing = run(list_issue_runs(client, SINCE))
        self.assertEqual(set(listing.runs), {"a", "b"})
        self.assertEqual([r.workflow_id for r in listing.runs["a"]], ["plan-issue-a", "implement-issue-a"])
        self.assertEqual(listing.runs["a"][1].run_id, "r2")
        self.assertEqual(listing.runs["a"][1].execution.status, "running")
        self.assertFalse(listing.truncated)

    def test_historico_completo(self) -> None:
        old_plan = fake_execution("plan-issue-X", start=NOW - timedelta(days=30), close=NOW - timedelta(days=30))
        implement = fake_execution("implement-issue-X", "r2", RUNNING, NOW - timedelta(hours=1))
        client = FakeVisibilityClient([old_plan, implement], selection=[implement])
        listing = run(list_issue_runs(client, SINCE))
        self.assertEqual(len(listing.runs["X"]), 2)
        history = client.queries[1]
        for workflow_id in ("'plan-issue-X'", "'implement-issue-X'", "'review-issue-X'"):
            self.assertIn(workflow_id, history)

    def test_primeira_query(self) -> None:
        client = FakeVisibilityClient()
        run(list_issue_runs(client, SINCE))
        first = client.queries[0]
        self.assertIn("FactoryOutcome = 'blocked'", first)
        self.assertIn("ExecutionStatus = 'Running'", first)
        for name in STAGE_WORKFLOW_TYPES:
            self.assertIn(f"'{name}'", first)
        self.assertIn("'2026-11-28T12:00:00Z'", first)
        self.assertEqual(len(client.queries), 1)  # sem issues, sem consulta de histórico

    def test_tipos_vem_das_classes(self) -> None:
        self.assertEqual(
            STAGE_WORKFLOW_TYPES, ("PlanIssueWorkflow", "ImplementIssueWorkflow", "ReviewIssueWorkflow")
        )

    def test_ignora_id_que_nao_e_de_etapa(self) -> None:
        client = FakeVisibilityClient([fake_execution("cancel-issue-X", start=NOW)])
        self.assertEqual(run(list_issue_runs(client, SINCE)).runs, {})

    def test_lotes(self) -> None:
        executions = [fake_execution(f"plan-issue-i{n}", start=NOW) for n in range(120)]
        client = FakeVisibilityClient(executions)
        listing = run(list_issue_runs(client, SINCE, batch=50))
        self.assertEqual(len(client.queries), 1 + 3)
        self.assertEqual(len(listing.runs), 120)

    def test_teto(self) -> None:
        executions = [fake_execution(f"plan-issue-i{n}", start=NOW) for n in range(3)]
        listing = run(list_issue_runs(FakeVisibilityClient(executions), SINCE, cap=2))
        self.assertTrue(listing.truncated)
        self.assertLessEqual(sum(len(v) for v in listing.runs.values()), 2)

    def test_erro_vira_temporal_unavailable(self) -> None:
        client = FakeVisibilityClient(error=RPCError("fora", RPCStatusCode.UNAVAILABLE, b""))
        with self.assertRaises(TemporalUnavailable):
            run(list_issue_runs(client, SINCE))
        with self.assertRaises(TemporalUnavailable):
            run(runs_for_issue(client, "x"))

    def test_runtime_error_vira_temporal_unavailable(self) -> None:
        with self.assertRaises(TemporalUnavailable):
            run(list_issue_runs(FakeVisibilityClient(error=RuntimeError("conexão")), SINCE))

    def test_visibility_lento_vira_temporal_unavailable(self) -> None:
        class Slow(FakeVisibilityClient):
            async def _iterate(self, query):
                await asyncio.sleep(1)
                yield None

        with self.assertRaises(TemporalUnavailable):
            run(list_issue_runs(Slow(), SINCE, timeout_s=0.05))

    def test_aspas_no_id_escapadas(self) -> None:
        client = FakeVisibilityClient([fake_execution("plan-issue-o'x", start=NOW)])
        listing = run(list_issue_runs(client, SINCE))
        self.assertIn("'plan-issue-o''x'", client.queries[1])
        self.assertEqual(list(listing.runs), ["o'x"])


class ExtraIdsTest(unittest.TestCase):
    def test_extra_ids_entram_no_historico(self) -> None:
        old = fake_execution("plan-issue-old", start=NOW - timedelta(days=60), close=NOW - timedelta(days=60))
        client = FakeVisibilityClient([old], selection=[])
        listing = run(list_issue_runs(client, SINCE, extra_ids=["old"]))
        self.assertEqual(len(listing.runs["old"]), 1)

    def test_runs_for_issues(self) -> None:
        client = FakeVisibilityClient(
            [fake_execution("plan-issue-a", start=NOW), fake_execution("review-issue-b", start=NOW)]
        )
        runs = run(runs_for_issues(client, ["a", "b"]))
        self.assertEqual(set(runs), {"a", "b"})
        self.assertEqual(len(client.queries), 1)


class RunsForIssueTest(unittest.TestCase):
    def test_so_a_issue(self) -> None:
        client = FakeVisibilityClient(
            [fake_execution("plan-issue-a", start=NOW), fake_execution("plan-issue-b", start=NOW)]
        )
        runs = run(runs_for_issue(client, "a"))
        self.assertEqual([r.issue_id for r in runs], ["a"])
        self.assertEqual(len(client.queries), 1)


if __name__ == "__main__":
    unittest.main()
