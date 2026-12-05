import unittest
import uuid

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from software_factory.orchestration.cancellation import render_pause_comment
from software_factory.orchestration.models import (
    CommentRequest,
    ExecutionEvent,
    PauseResult,
    PlanIssueInput,
    UsageReportRequest,
)
from software_factory.orchestration.pause_workflow import PauseIssueWorkflow

ISSUE = PlanIssueInput(
    issue_id="issue-1", identifier="PER-1", title="t", description=None, url=None
)


class FakeActivities:
    def __init__(self, stopped: list[str]) -> None:
        self.stopped = stopped
        self.calls: list[str] = []
        self.comments: list[CommentRequest] = []
        self.events: list[ExecutionEvent] = []

    @activity.defn(name="stop_issue_workflows")
    async def stop_issue_workflows(self, issue_id: str) -> list[str]:
        self.calls.append("stop")
        return self.stopped

    @activity.defn(name="post_comment")
    async def post_comment(self, request: CommentRequest) -> str:
        self.calls.append("post_comment")
        self.comments.append(request)
        return request.comment_id

    @activity.defn(name="token_usage_report")
    async def token_usage_report(self, request: UsageReportRequest) -> str:
        self.calls.append("token_usage_report")
        return "tokens"

    @activity.defn(name="record_event")
    async def record_event(self, event: ExecutionEvent) -> None:
        self.events.append(event)

    @activity.defn(name="upsert_comment")
    async def upsert_comment(self, request: CommentRequest) -> str:
        self.calls.append("upsert_comment")
        return request.comment_id


class TestPauseIssueWorkflow(unittest.IsolatedAsyncioTestCase):
    async def run_workflow(self, fake: FakeActivities) -> PauseResult:
        task_queue = f"test-{uuid.uuid4()}"
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue=task_queue,
                workflows=[PauseIssueWorkflow],
                activities=[
                    fake.stop_issue_workflows,
                    fake.post_comment,
                    fake.token_usage_report,
                    fake.upsert_comment,
                    fake.record_event,
                ],
            ):
                return await env.client.execute_workflow(
                    PauseIssueWorkflow.run,
                    ISSUE,
                    id=f"pause-issue-{uuid.uuid4()}",
                    task_queue=task_queue,
                )

    async def test_stops_and_comments(self) -> None:
        fake = FakeActivities(["implement-issue-issue-1"])
        result = await self.run_workflow(fake)
        self.assertEqual(result, PauseResult("PER-1", ("implement-issue-issue-1",)))
        self.assertEqual(
            fake.calls, ["stop", "post_comment", "token_usage_report", "upsert_comment"]
        )
        body = fake.comments[0].body
        self.assertIn("pausou", body)
        self.assertIn("Implementação", body)
        self.assertIn("To Do", body)

    async def test_nothing_running_is_silent(self) -> None:
        fake = FakeActivities([])
        result = await self.run_workflow(fake)
        self.assertEqual(result, PauseResult("PER-1"))
        self.assertEqual(fake.calls, ["stop"])
        self.assertEqual(fake.events, [])

    async def test_pause_records_stopped_per_workflow(self) -> None:
        fake = FakeActivities(["implement-issue-x", "review-issue-x"])
        await self.run_workflow(fake)
        self.assertEqual(
            [(e.workflow_id, e.run_id) for e in fake.events],
            [("implement-issue-x", None), ("review-issue-x", None)],
        )
        for event in fake.events:
            self.assertEqual(event.kind, "stopped")
            self.assertEqual(event.level, "INFO")
            self.assertEqual(event.issue_id, "issue-1")
            self.assertEqual(event.text, "Execução pausada (issue em Paused).")


class TestRenderPauseComment(unittest.TestCase):
    def test_lists_stages_and_how_to_resume(self) -> None:
        body = render_pause_comment(
            "PER-1", ["plan-issue-issue-1", "review-issue-issue-1"]
        )
        self.assertIn("**software-factory pausou a execução de PER-1.**", body)
        self.assertIn("Etapas interrompidas: Planejamento, Review", body)
        self.assertIn("`factory/PER-1` e a PR", body)
        self.assertIn("Pergunta pendente", body)
        self.assertIn("mova a issue para To Do", body)


if __name__ == "__main__":
    unittest.main()
