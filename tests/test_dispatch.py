import unittest

from temporalio.exceptions import WorkflowAlreadyStartedError

from software_factory.orchestration.dispatch import (
    ISSUE_WORKFLOWS,
    KIND_IMPLEMENT,
    KIND_PLAN,
    KIND_REVIEW,
    issue_workflow_id,
    start_cancel_workflow,
    start_issue_workflow,
    start_pause_workflow,
    start_unblock_workflow,
)
from software_factory.orchestration.cancel_workflow import CancelIssueWorkflow
from software_factory.orchestration.implement_workflow import ImplementIssueWorkflow
from software_factory.orchestration.models import PlanIssueInput, UnblockInput
from software_factory.orchestration.pause_workflow import PauseIssueWorkflow
from software_factory.orchestration.review_workflow import ReviewIssueWorkflow
from software_factory.orchestration.token_usage import stage_for_workflow
from software_factory.orchestration.unblock_workflow import UnblockDependentsWorkflow
from software_factory.orchestration.workflow import PlanIssueWorkflow

ISSUE = PlanIssueInput(
    issue_id="issue-1", identifier="ENG-12", title="Login", description=None, url=None
)


class FakeClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.started: list[tuple[tuple, dict]] = []

    async def start_workflow(self, *args, **kwargs) -> None:
        self.started.append((args, kwargs))
        if self.error:
            raise self.error


class TestStartUnblockWorkflow(unittest.IsolatedAsyncioTestCase):
    async def test_starts_unblock_workflow(self) -> None:
        client = FakeClient()
        self.assertTrue(
            await start_unblock_workflow(client, "q", "issue-1", ("Bug", "Feature"))
        )
        ((args, kwargs),) = client.started
        self.assertIs(args[0], UnblockDependentsWorkflow.run)
        self.assertEqual(args[1], UnblockInput("issue-1", ("Bug", "Feature")))
        self.assertEqual(kwargs["id"], "unblock-dependents-issue-1")
        self.assertEqual(kwargs["task_queue"], "q")

    async def test_already_started_returns_false(self) -> None:
        client = FakeClient(
            WorkflowAlreadyStartedError("unblock-dependents-issue-1", "UnblockDependentsWorkflow")
        )
        self.assertFalse(await start_unblock_workflow(client, "q", "issue-1", ("Bug",)))


class TestStartCancelWorkflow(unittest.IsolatedAsyncioTestCase):
    async def test_start_cancel_workflow(self) -> None:
        client = FakeClient()
        self.assertTrue(await start_cancel_workflow(client, "q", ISSUE))
        ((args, kwargs),) = client.started
        self.assertIs(args[0], CancelIssueWorkflow.run)
        self.assertEqual(args[1], ISSUE)
        self.assertEqual(kwargs["id"], "cancel-issue-issue-1")
        self.assertEqual(kwargs["task_queue"], "q")

    async def test_already_started_returns_false(self) -> None:
        client = FakeClient(WorkflowAlreadyStartedError("cancel-issue-issue-1", "CancelIssueWorkflow"))
        self.assertFalse(await start_cancel_workflow(client, "q", ISSUE))


class TestStartPauseWorkflow(unittest.IsolatedAsyncioTestCase):
    async def test_start_pause_workflow(self) -> None:
        client = FakeClient()
        self.assertTrue(await start_pause_workflow(client, "q", ISSUE))
        ((args, kwargs),) = client.started
        self.assertIs(args[0], PauseIssueWorkflow.run)
        self.assertEqual(args[1], ISSUE)
        self.assertEqual(kwargs["id"], "pause-issue-issue-1")
        self.assertEqual(kwargs["task_queue"], "q")

    async def test_already_started_returns_false(self) -> None:
        client = FakeClient(WorkflowAlreadyStartedError("pause-issue-issue-1", "PauseIssueWorkflow"))
        self.assertFalse(await start_pause_workflow(client, "q", ISSUE))


class TestStartIssueWorkflow(unittest.IsolatedAsyncioTestCase):
    async def test_starts_each_kind(self) -> None:
        cases = [
            (KIND_PLAN, PlanIssueWorkflow.run, "plan-issue"),
            (KIND_IMPLEMENT, ImplementIssueWorkflow.run, "implement-issue"),
            (KIND_REVIEW, ReviewIssueWorkflow.run, "review-issue"),
        ]
        for kind, run, prefix in cases:
            with self.subTest(kind=kind):
                client = FakeClient()
                self.assertTrue(await start_issue_workflow(client, "q", kind, ISSUE))
                ((args, kwargs),) = client.started
                self.assertIs(args[0], run)
                self.assertIs(args[1], ISSUE)
                self.assertEqual(kwargs["id"], f"{prefix}-issue-1")
                self.assertEqual(kwargs["task_queue"], "q")

    async def test_already_started_returns_false(self) -> None:
        client = FakeClient(WorkflowAlreadyStartedError("plan-issue-issue-1", "PlanIssueWorkflow"))
        self.assertFalse(await start_issue_workflow(client, "q", KIND_PLAN, ISSUE))

    async def test_other_errors_propagate(self) -> None:
        client = FakeClient(RuntimeError("temporal fora"))
        with self.assertRaises(RuntimeError):
            await start_issue_workflow(client, "q", KIND_PLAN, ISSUE)


class TestTokenStagePrefixes(unittest.TestCase):
    def test_token_stage_prefixes_match_workflows(self) -> None:
        for kind in ISSUE_WORKFLOWS:
            with self.subTest(kind=kind):
                self.assertEqual(stage_for_workflow(issue_workflow_id(kind, "x")), (kind, "x"))
