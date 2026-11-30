import json
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
from google.protobuf.duration_pb2 import Duration
from temporalio.api.workflowservice.v1 import DescribeNamespaceResponse
from temporalio.exceptions import ApplicationError, WorkflowAlreadyStartedError

from software_factory.linear.client import LinearClient
from software_factory.orchestration.models import (
    PendingIssue,
    PlanIssueInput,
    ReconcileInput,
    UnblockInput,
)
from software_factory.orchestration.reconcile_activities import ReconcileActivities
from tests.payloads import BUG, DOCS, FEATURE
from tests.test_reconcile import TRIGGERS, node

PENDING = PendingIssue(
    kind="implement",
    issue=PlanIssueInput(
        issue_id="issue-1", identifier="ENG-12", title="Login", description=None, url=None
    ),
    triggered_at="2026-11-16T10:00:00.000Z",
)


class FakeTemporal:
    def __init__(
        self,
        count: int = 0,
        start_error: Exception | None = None,
        retention: timedelta = timedelta(days=3650),
    ) -> None:
        self.count = count
        self.start_error = start_error
        self.queries: list[str] = []
        self.started: list[tuple[tuple, dict]] = []
        self.namespace = "default"
        self.described: list[str] = []
        response = DescribeNamespaceResponse()
        response.config.workflow_execution_retention_ttl.CopyFrom(
            Duration(seconds=int(retention.total_seconds()))
        )

        async def describe_namespace(request):
            self.described.append(request.namespace)
            return response

        self.workflow_service = SimpleNamespace(describe_namespace=describe_namespace)

    async def count_workflows(self, query: str) -> SimpleNamespace:
        self.queries.append(query)
        return SimpleNamespace(count=self.count)

    async def start_workflow(self, *args, **kwargs) -> None:
        self.started.append((args, kwargs))
        if self.start_error:
            raise self.start_error


def linear_pages(pages: list[dict], requests: list[httpx.Request]) -> LinearClient:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": {"issues": pages[len(requests) - 1]}})

    return LinearClient("lin-key", transport=httpx.MockTransport(handler))


def activities(temporal: FakeTemporal, linear: LinearClient | None = None) -> ReconcileActivities:
    return ReconcileActivities(linear or LinearClient("k"), temporal, "q")


class TestListPendingIssues(unittest.IsolatedAsyncioTestCase):
    async def test_lists_all_pages(self) -> None:
        review = dict(node("In Review", [BUG]), id="issue-2")
        unlabeled = dict(node("To Do", [DOCS]), id="issue-3")
        pages = [
            {"nodes": [node("To Do", [FEATURE])], "pageInfo": {"hasNextPage": True, "endCursor": "c1"}},
            {"nodes": [review, unlabeled], "pageInfo": {"hasNextPage": False, "endCursor": "c2"}},
        ]
        requests: list[httpx.Request] = []
        result = await activities(FakeTemporal(), linear_pages(pages, requests)).list_pending_issues(
            ReconcileInput(trigger_labels=("Feature", "Bug"))
        )
        self.assertEqual([(p.kind, p.issue.issue_id) for p in result], [("plan", "issue-1"), ("review", "issue-2")])
        self.assertEqual(len(requests), 2)
        self.assertIn("inverseRelations(first: 20)", json.loads(requests[0].content)["query"])
        self.assertIsNone(json.loads(requests[0].content)["variables"]["after"])
        self.assertEqual(json.loads(requests[1].content)["variables"]["after"], "c1")


class TestStartMissedWorkflow(unittest.IsolatedAsyncioTestCase):
    async def test_skips_when_run_after_trigger(self) -> None:
        temporal = FakeTemporal(count=1)
        self.assertFalse(await activities(temporal).start_missed_workflow(PENDING))
        self.assertEqual(temporal.started, [])

    async def test_query_uses_skew_tolerance(self) -> None:
        temporal = FakeTemporal(count=1)
        await activities(temporal).start_missed_workflow(PENDING)
        self.assertEqual(
            temporal.queries,
            ["WorkflowId = 'implement-issue-issue-1' AND StartTime >= '2026-11-16T09:58:00Z'"],
        )

    async def test_query_without_skew_tolerance_uses_exact_trigger(self) -> None:
        temporal = FakeTemporal(count=1)
        exact = PendingIssue(
            kind=PENDING.kind,
            issue=PENDING.issue,
            triggered_at=PENDING.triggered_at,
            skew_tolerance=False,
        )
        await activities(temporal).start_missed_workflow(exact)
        self.assertEqual(
            temporal.queries,
            ["WorkflowId = 'implement-issue-issue-1' AND StartTime >= '2026-11-16T10:00:00Z'"],
        )

    async def test_starts_when_no_run(self) -> None:
        temporal = FakeTemporal(count=0)
        self.assertTrue(await activities(temporal).start_missed_workflow(PENDING))
        ((args, kwargs),) = temporal.started
        self.assertIs(args[1], PENDING.issue)
        self.assertEqual(kwargs["id"], "implement-issue-issue-1")
        self.assertEqual(kwargs["task_queue"], "q")

    async def test_running_workflow_is_skipped(self) -> None:
        temporal = FakeTemporal(
            count=0, start_error=WorkflowAlreadyStartedError("implement-issue-issue-1", "x")
        )
        self.assertFalse(await activities(temporal).start_missed_workflow(PENDING))

    async def test_skips_trigger_older_than_retention(self) -> None:
        # Runs fechados há mais que a retenção somem da visibility: sem como saber se já rodou.
        temporal = FakeTemporal(count=0, retention=timedelta(days=1))
        old = datetime.now(UTC) - timedelta(days=2)
        stale = PendingIssue(
            kind=PENDING.kind,
            issue=PENDING.issue,
            triggered_at=old.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        )
        self.assertFalse(await activities(temporal).start_missed_workflow(stale))
        self.assertEqual(temporal.described, ["default"])
        self.assertEqual(temporal.queries, [])
        self.assertEqual(temporal.started, [])

    async def test_recent_trigger_within_retention_starts(self) -> None:
        temporal = FakeTemporal(count=0, retention=timedelta(days=1))
        recent = datetime.now(UTC) - timedelta(hours=1)
        fresh = PendingIssue(
            kind=PENDING.kind,
            issue=PENDING.issue,
            triggered_at=recent.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        )
        self.assertTrue(await activities(temporal).start_missed_workflow(fresh))


def blocker(identifier: str, state_type: str, completed_at: str | None = None) -> dict:
    return {
        "type": "blocks",
        "issue": {
            "identifier": identifier,
            "title": "t",
            "url": None,
            "completedAt": completed_at,
            "state": {"name": state_type, "type": state_type},
        },
    }


def dependent(issue_id: str, identifier: str, state: str, labels: list, blockers: list) -> dict:
    n = dict(node(state, labels, relations=blockers), id=issue_id, identifier=identifier)
    return {"type": "blocks", "relatedIssue": n}


class TestListUnblockedDependents(unittest.IsolatedAsyncioTestCase):
    async def run_list(self, relations: list[dict], issue: dict | None = None) -> list[PendingIssue]:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            data = {"issue": issue if issue is not None else {"relations": {"nodes": relations}}}
            return httpx.Response(200, json={"data": data})

        linear = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        result = await activities(FakeTemporal(), linear).list_unblocked_dependents(
            UnblockInput("issue-1", TRIGGERS)
        )
        self.assertEqual(json.loads(requests[0].content)["variables"], {"id": "issue-1"})
        return result

    async def test_lists_dependent_in_todo_with_label(self) -> None:
        done = blocker("ENG-12", "completed", "2026-11-20T10:00:00.000Z")
        pendings = await self.run_list([dependent("issue-20", "ENG-20", "To Do", [FEATURE], [done])])
        self.assertEqual([p.issue.identifier for p in pendings], ["ENG-20"])
        self.assertEqual(pendings[0].kind, "plan")
        self.assertFalse(pendings[0].skew_tolerance)
        self.assertEqual(pendings[0].triggered_at, "2026-11-20T10:00:00.000Z")

    async def test_skips_dependent_with_other_open_blocker(self) -> None:
        done = blocker("ENG-12", "completed", "2026-11-20T10:00:00.000Z")
        open_ = blocker("ENG-13", "started")
        self.assertEqual(
            await self.run_list([dependent("issue-20", "ENG-20", "To Do", [FEATURE], [done, open_])]),
            [],
        )

    async def test_skips_dependent_outside_todo_or_without_label(self) -> None:
        done = blocker("ENG-12", "completed", "2026-11-20T10:00:00.000Z")
        self.assertEqual(
            await self.run_list(
                [
                    dependent("issue-21", "ENG-21", "Backlog", [FEATURE], [done]),
                    dependent("issue-22", "ENG-22", "To Do", [DOCS], [done]),
                    dependent("issue-23", "ENG-23", "In Progress", [FEATURE], [done]),
                ]
            ),
            [],
        )

    async def test_skips_non_blocks_relation(self) -> None:
        rel = dependent("issue-20", "ENG-20", "To Do", [FEATURE], [])
        rel["type"] = "related"
        self.assertEqual(await self.run_list([rel]), [])

    async def test_missing_issue_is_non_retryable(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"data": {"issue": None}})

        linear = LinearClient("k", transport=httpx.MockTransport(handler))
        with self.assertRaises(ApplicationError) as ctx:
            await activities(FakeTemporal(), linear).list_unblocked_dependents(
                UnblockInput("issue-1", TRIGGERS)
            )
        self.assertTrue(ctx.exception.non_retryable)
