import json
import unittest

import httpx
from temporalio.exceptions import ApplicationError, WorkflowAlreadyStartedError

from software_factory.linear.client import LinearClient
from software_factory.orchestration.models import PlanIssueInput, RepoHolders, RepoQueueRequest
from software_factory.orchestration.repo_activities import ISSUE_REPO_QUERY
from software_factory.orchestration.queue_activities import QueueActivities
from tests.test_reconcile_activities import FakeTemporal
from tests.test_repo_queue import node

LABELS = ("feature",)


def linear_for(responses: list[dict], requests: list[dict]) -> LinearClient:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"data": responses[len(requests) - 1]})

    return LinearClient("lin-key", transport=httpx.MockTransport(handler))


def page(nodes: list[dict], cursor: str | None = None) -> dict:
    return {
        "issues": {
            "nodes": nodes,
            "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor},
        }
    }


def queue(linear: LinearClient, temporal: FakeTemporal | None = None) -> QueueActivities:
    return QueueActivities(linear, temporal or FakeTemporal(), "q", LABELS)


class TestQueueActivities(unittest.IsolatedAsyncioTestCase):
    async def test_holders_paginates_and_filters(self) -> None:
        requests: list[dict] = []
        linear = linear_for(
            [
                page([node("a", "To Do"), node("b", "In Progress", repo="acme/other")], "c1"),
                page([node("c", "In Review"), node("d", "In Progress", labels=())]),
            ],
            requests,
        )
        found = await queue(linear).list_repo_holders(RepoQueueRequest(repo="acme/app"))
        self.assertEqual([h.identifier for h in found.holders], ["C"])
        self.assertEqual([r["variables"]["after"] for r in requests], [None, "c1"])

    async def test_holders_excludes_issue(self) -> None:
        linear = linear_for([page([node("a", "In Progress")])], [])
        found = await queue(linear).list_repo_holders(
            RepoQueueRequest(repo="acme/app", exclude_issue_id="a")
        )
        self.assertEqual(found, RepoHolders(holders=(), issue_state="In Progress"))

    async def test_holders_issue_state_none_when_not_listed(self) -> None:
        linear = linear_for([page([node("b", "In Progress")])], [])
        found = await queue(linear).list_repo_holders(
            RepoQueueRequest(repo="acme/app", exclude_issue_id="a")
        )
        self.assertEqual(len(found.holders), 1)
        self.assertIsNone(found.issue_state)

    async def test_holders_requires_repo(self) -> None:
        with self.assertRaises(ApplicationError):
            await queue(linear_for([], [])).list_repo_holders(RepoQueueRequest())

    async def test_queue_query_covers_todo_and_holding_states(self) -> None:
        requests: list[dict] = []
        await queue(linear_for([page([])], requests)).list_queue_heads(RepoQueueRequest())
        query = requests[0]["query"]
        for state in ("To Do", "In Planning", "In Progress", "In Review"):
            self.assertIn(f'eqIgnoreCase: "{state}"', query)
        self.assertIn("first: 25", query)
        self.assertIn("attachments(first: 20)", query)
        self.assertIn("externalLinks(first: 10)", query)

    async def test_queue_query_filters_trigger_labels_by_variable(self) -> None:
        requests: list[dict] = []
        linear = linear_for([page([])], requests)
        await QueueActivities(linear, FakeTemporal(), "q", ("Feature", "bug")).list_queue_heads(
            RepoQueueRequest()
        )
        query = requests[0]["query"]
        self.assertIn("$labelFilter: IssueLabelFilter!", query)
        self.assertIn("labels: { some: $labelFilter }", query)
        self.assertEqual(
            requests[0]["variables"]["labelFilter"],
            {"or": [{"name": {"eqIgnoreCase": "Feature"}}, {"name": {"eqIgnoreCase": "bug"}}]},
        )

    async def test_queue_heads_for_repo(self) -> None:
        nodes = [
            node("a", "To Do", repo="acme/app"),
            node("b", "To Do", repo="acme/other"),
        ]
        heads = await queue(linear_for([page(nodes)], [])).list_queue_heads(
            RepoQueueRequest(repo="acme/app")
        )
        self.assertEqual([h.issue.identifier for h in heads], ["A"])

    async def test_issue_repo_of_returns_repo(self) -> None:
        found = {"attachments": {"nodes": []}, "project": node("a", "To Do")["project"]}
        linear = linear_for([{"issue": found}], [])
        self.assertEqual(await queue(linear).issue_repo_of("a"), "acme/app")

    async def test_issue_repo_of_uses_resolve_repo_limits(self) -> None:
        requests: list[dict] = []
        await queue(linear_for([{"issue": None}], requests)).issue_repo_of("a")
        self.assertEqual(requests[0]["query"], ISSUE_REPO_QUERY)
        self.assertNotIn("attachments(first: 20)", requests[0]["query"])

    async def test_issue_repo_of_pin_beats_project(self) -> None:
        found = {
            "attachments": {"nodes": [{"url": "https://github.com/acme/pinned/tree/factory/A"}]},
            "project": node("a", "To Do")["project"],
        }
        self.assertEqual(await queue(linear_for([{"issue": found}], [])).issue_repo_of("a"), "acme/pinned")

    async def test_issue_repo_of_returns_none_when_unresolvable(self) -> None:
        linear = linear_for([{"issue": {"attachments": {"nodes": []}, "project": None}}], [])
        self.assertIsNone(await queue(linear).issue_repo_of("a"))

    async def test_issue_repo_of_missing_issue_is_none(self) -> None:
        self.assertIsNone(await queue(linear_for([{"issue": None}], [])).issue_repo_of("a"))

    async def test_start_plan_workflow_starts(self) -> None:
        temporal = FakeTemporal()
        issue = PlanIssueInput("i1", "ENG-1", "T", None, None)
        self.assertTrue(await queue(linear_for([], []), temporal).start_plan_workflow(issue))
        self.assertEqual(temporal.started[0][1]["id"], "plan-issue-i1")

    async def test_start_plan_workflow_already_running_returns_false(self) -> None:
        temporal = FakeTemporal(
            start_error=WorkflowAlreadyStartedError("plan-issue-i1", "PlanIssueWorkflow")
        )
        issue = PlanIssueInput("i1", "ENG-1", "T", None, None)
        self.assertFalse(await queue(linear_for([], []), temporal).start_plan_workflow(issue))
