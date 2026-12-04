import json
import unittest
from typing import Any

import httpx
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from software_factory.linear.client import LinearClient
from software_factory.orchestration.linear_activities import LinearActivities
from software_factory.orchestration.models import (
    AttachLinkRequest,
    BlocksRelationRequest,
    CommentRequest,
    CreateIssueRequest,
    FollowUpIssue,
    MoveIssueRequest,
    SubIssue,
    SubIssueRequest,
)

TEAM_STATES = [
    {"id": "state-todo", "name": "To Do"},
    {"id": "state-planning", "name": "In Planning"},
    {"id": "state-progress", "name": "In Progress"},
    {"id": "state-done", "name": "Done"},
]


def issue_response(state_name: str, states: list[dict[str, str]] = TEAM_STATES) -> dict[str, Any]:
    current = next((s for s in states if s["name"].lower() == state_name.lower()), None)
    state = {"id": current["id"] if current else "state-other", "name": state_name}
    return {"data": {"issue": {"state": state, "team": {"states": {"nodes": states}}}}}


UPDATE_OK = {"data": {"issueUpdate": {"success": True}}}


class TestMoveIssue(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)

    async def run_move(self, request: MoveIssueRequest, *responses: dict[str, Any]) -> bool:
        self.responses.extend(responses)
        return await ActivityEnvironment().run(self.activities.move_issue, request)

    def variables(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)["variables"]

    async def test_moves_from_todo_to_in_planning(self) -> None:
        moved = await self.run_move(
            MoveIssueRequest("issue-1", to_state="In Planning", from_state="To Do"),
            issue_response("To Do"),
            UPDATE_OK,
        )
        self.assertTrue(moved)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.variables(0), {"id": "issue-1"})
        self.assertEqual(self.variables(1), {"id": "issue-1", "stateId": "state-planning"})

    async def test_skips_when_not_in_from_state(self) -> None:
        moved = await self.run_move(
            MoveIssueRequest("issue-1", to_state="In Planning", from_state="To Do"),
            issue_response("Done"),
        )
        self.assertFalse(moved)
        self.assertEqual(len(self.requests), 1)

    async def test_already_in_target_state_is_noop(self) -> None:
        moved = await self.run_move(
            MoveIssueRequest("issue-1", to_state="In Progress"), issue_response("in progress")
        )
        self.assertTrue(moved)
        self.assertEqual(len(self.requests), 1)

    async def test_moves_without_guard(self) -> None:
        moved = await self.run_move(
            MoveIssueRequest("issue-1", to_state="In Progress"),
            issue_response("In Planning"),
            UPDATE_OK,
        )
        self.assertTrue(moved)
        self.assertEqual(self.variables(1), {"id": "issue-1", "stateId": "state-progress"})

    async def test_unknown_target_state_is_non_retryable(self) -> None:
        states = [s for s in TEAM_STATES if s["name"] != "In Planning"]
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_move(
                MoveIssueRequest("issue-1", to_state="In Planning", from_state="To Do"),
                issue_response("To Do", states),
            )
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("In Planning", str(ctx.exception))

    async def test_missing_required_state_fails_even_when_guard_skips(self) -> None:
        states = [s for s in TEAM_STATES if s["name"] != "In Progress"]
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_move(
                MoveIssueRequest(
                    "issue-1",
                    to_state="In Planning",
                    from_state="To Do",
                    require_states=("In Progress",),
                ),
                issue_response("Done", states),
            )
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("In Progress", str(ctx.exception))
        self.assertEqual(len(self.requests), 1)

    async def test_missing_issue_is_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_move(
                MoveIssueRequest("issue-1", to_state="In Planning"), {"data": {"issue": None}}
            )
        self.assertTrue(ctx.exception.non_retryable)

    async def test_unsuccessful_update_raises(self) -> None:
        with self.assertRaises(ApplicationError):
            await self.run_move(
                MoveIssueRequest("issue-1", to_state="In Progress"),
                issue_response("In Planning"),
                {"data": {"issueUpdate": {"success": False}}},
            )


class TestPostComment(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)

    async def run_post(self, request: CommentRequest, *responses: dict[str, Any]) -> str:
        self.responses.extend(responses)
        return await ActivityEnvironment().run(self.activities.post_comment, request)

    def variables(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)["variables"]

    async def test_creates_comment(self) -> None:
        result = await self.run_post(
            CommentRequest("issue-1", "c-1", "Pergunta?"),
            {"data": {"issue": {"comments": {"nodes": []}}}},
            {"data": {"commentCreate": {"success": True, "comment": {"id": "c-1"}}}},
        )
        self.assertEqual(result, "c-1")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.variables(0), {"issueId": "issue-1", "commentId": "c-1"})
        self.assertEqual(
            self.variables(1),
            {"input": {"id": "c-1", "issueId": "issue-1", "body": "Pergunta?"}},
        )

    async def test_retry_after_create_is_noop(self) -> None:
        result = await self.run_post(
            CommentRequest("issue-1", "c-1", "Pergunta?"),
            {"data": {"issue": {"comments": {"nodes": [{"id": "c-1"}]}}}},
        )
        self.assertEqual(result, "c-1")
        self.assertEqual(len(self.requests), 1)

    async def test_missing_issue_is_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_post(
                CommentRequest("issue-1", "c-1", "Pergunta?"), {"data": {"issue": None}}
            )
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(len(self.requests), 1)

    async def test_unsuccessful_create_is_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_post(
                CommentRequest("issue-1", "c-1", "Pergunta?"),
                {"data": {"issue": {"comments": {"nodes": []}}}},
                {"data": {"commentCreate": {"success": False, "comment": None}}},
            )
        self.assertFalse(ctx.exception.non_retryable)


class TestUpsertComment(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)

    async def run_upsert(self, request: CommentRequest, *responses: dict[str, Any]) -> str:
        self.responses.extend(responses)
        return await ActivityEnvironment().run(self.activities.upsert_comment, request)

    def variables(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)["variables"]

    async def test_upsert_creates_when_missing(self) -> None:
        result = await self.run_upsert(
            CommentRequest("issue-1", "c-1", "Tokens"),
            {"data": {"issue": {"comments": {"nodes": []}}}},
            {"data": {"commentCreate": {"success": True, "comment": {"id": "c-1"}}}},
        )
        self.assertEqual(result, "c-1")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(
            self.variables(1),
            {"input": {"id": "c-1", "issueId": "issue-1", "body": "Tokens"}},
        )

    async def test_upsert_updates_when_exists(self) -> None:
        result = await self.run_upsert(
            CommentRequest("issue-1", "c-1", "Novo corpo"),
            {"data": {"issue": {"comments": {"nodes": [{"id": "c-1"}]}}}},
            {"data": {"commentUpdate": {"success": True}}},
        )
        self.assertEqual(result, "c-1")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.variables(1), {"id": "c-1", "body": "Novo corpo"})
        self.assertIn("commentUpdate", json.loads(self.requests[1].content)["query"])

    async def test_upsert_update_not_success_raises(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_upsert(
                CommentRequest("issue-1", "c-1", "Tokens"),
                {"data": {"issue": {"comments": {"nodes": [{"id": "c-1"}]}}}},
                {"data": {"commentUpdate": {"success": False}}},
            )
        self.assertFalse(ctx.exception.non_retryable)

    async def test_upsert_issue_not_found_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_upsert(
                CommentRequest("issue-1", "c-1", "Tokens"), {"data": {"issue": None}}
            )
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(len(self.requests), 1)


class TestCreateIssue(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)
        self.request = CreateIssueRequest("issue-1", "new-1", "Follow-up", "Detalhes")

    async def run_create(self, *responses: dict[str, Any]) -> FollowUpIssue:
        self.responses.extend(responses)
        return await ActivityEnvironment().run(self.activities.create_issue, self.request)

    def variables(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)["variables"]

    def create_responses(self) -> tuple[dict[str, Any], ...]:
        return (
            {"data": {"issues": {"nodes": []}}},
            {"data": {"issue": {"team": {"id": "team-1"}}}},
            {
                "data": {
                    "issueCreate": {
                        "success": True,
                        "issue": {"identifier": "SW-9", "url": "https://linear.app/x/SW-9"},
                    }
                }
            },
        )

    async def test_creates_issue_in_origin_team(self) -> None:
        result = await self.run_create(*self.create_responses())
        self.assertEqual(result, FollowUpIssue("SW-9", "https://linear.app/x/SW-9"))
        self.assertEqual(len(self.requests), 3)
        issue_input = self.variables(2)["input"]
        self.assertEqual(issue_input["id"], "new-1")
        self.assertEqual(issue_input["teamId"], "team-1")
        self.assertEqual(issue_input["title"], "Follow-up")
        self.assertEqual(issue_input["description"], "Detalhes")

    async def test_creates_issue_without_labels(self) -> None:
        await self.run_create(*self.create_responses())
        self.assertNotIn("labelIds", self.variables(2)["input"])

    async def test_retry_after_create_is_noop(self) -> None:
        result = await self.run_create(
            {"data": {"issues": {"nodes": [{"identifier": "SW-9", "url": "https://u/SW-9"}]}}}
        )
        self.assertEqual(result, FollowUpIssue("SW-9", "https://u/SW-9"))
        self.assertEqual(len(self.requests), 1)

    async def test_missing_origin_is_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_create(
                {"data": {"issues": {"nodes": []}}}, {"data": {"issue": None}}
            )
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(len(self.requests), 2)

    async def test_unsuccessful_create_is_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_create(
                {"data": {"issues": {"nodes": []}}},
                {"data": {"issue": {"team": {"id": "team-1"}}}},
                {"data": {"issueCreate": {"success": False, "issue": None}}},
            )
        self.assertFalse(ctx.exception.non_retryable)


NOT_FOUND = {"data": {"issues": {"nodes": []}}}
STATE_TODO = {"id": "state-todo", "name": "To Do", "type": "unstarted", "position": 1}
BACKLOG_2 = {"id": "state-backlog-2", "name": "Icebox", "type": "backlog", "position": 2}
BACKLOG_1 = {"id": "state-backlog-1", "name": "Backlog", "type": "backlog", "position": 1}


def parent_response(
    states: list[dict[str, Any]], project: dict[str, str] | None = {"id": "proj-1"}
) -> dict[str, Any]:
    return {
        "data": {
            "issue": {
                "team": {"id": "team-1", "states": {"nodes": states}},
                "project": project,
                "labels": {"nodes": [{"id": "label-feature"}]},
            }
        }
    }


CREATED = {
    "data": {
        "issueCreate": {
            "success": True,
            "issue": {
                "id": "sub-uuid",
                "identifier": "ENG-13",
                "url": "https://linear.app/x/ENG-13",
                "state": {"name": "Backlog"},
            },
        }
    }
}


class TestCreateSubIssue(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)
        self.request = SubIssueRequest("issue-1", "sub-uuid", "Parte 1", "Escopo")

    async def run_create(self, *responses: dict[str, Any]) -> SubIssue:
        self.responses.extend(responses)
        return await ActivityEnvironment().run(self.activities.create_sub_issue, self.request)

    def variables(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)["variables"]

    async def test_sub_issue_created_in_backlog_with_parent_labels_and_project(self) -> None:
        sub = await self.run_create(
            NOT_FOUND, parent_response([STATE_TODO, BACKLOG_2, BACKLOG_1]), CREATED
        )
        self.assertEqual(sub, SubIssue("sub-uuid", "ENG-13", "https://linear.app/x/ENG-13", "Backlog"))
        self.assertEqual(self.variables(0), {"id": "sub-uuid"})
        self.assertEqual(self.variables(1), {"id": "issue-1"})
        input_ = self.variables(2)["input"]
        self.assertEqual(input_["stateId"], "state-backlog-1")
        self.assertEqual(input_["parentId"], "issue-1")
        self.assertEqual(input_["labelIds"], ["label-feature"])
        self.assertEqual(input_["projectId"], "proj-1")
        self.assertEqual(input_["id"], "sub-uuid")
        self.assertEqual(input_["teamId"], "team-1")
        self.assertEqual(input_["title"], "Parte 1")
        self.assertEqual(input_["description"], "Escopo")

    async def test_existing_sub_issue_is_returned_without_mutation(self) -> None:
        found = {
            "data": {
                "issues": {
                    "nodes": [
                        {
                            "id": "sub-uuid",
                            "identifier": "ENG-13",
                            "url": "https://linear.app/x/ENG-13",
                            "state": {"name": "To Do"},
                        }
                    ]
                }
            }
        }
        sub = await self.run_create(found)
        self.assertEqual(sub, SubIssue("sub-uuid", "ENG-13", "https://linear.app/x/ENG-13", "To Do"))
        self.assertEqual(len(self.requests), 1)

    async def test_parent_without_project_omits_project_id(self) -> None:
        await self.run_create(NOT_FOUND, parent_response([BACKLOG_1], project=None), CREATED)
        self.assertNotIn("projectId", self.variables(2)["input"])

    async def test_team_without_backlog_fails_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_create(NOT_FOUND, parent_response([STATE_TODO]))
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(len(self.requests), 2)

    async def test_missing_parent_fails_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_create(NOT_FOUND, {"data": {"issue": None}})
        self.assertTrue(ctx.exception.non_retryable)

    async def test_unsuccessful_create_is_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_create(
                NOT_FOUND,
                parent_response([BACKLOG_1]),
                {"data": {"issueCreate": {"success": False, "issue": None}}},
            )
        self.assertFalse(ctx.exception.non_retryable)


def blocker_relations(*relations: tuple[str, str]) -> dict[str, Any]:
    nodes = [{"type": type_, "relatedIssue": {"id": related}} for type_, related in relations]
    return {"data": {"issue": {"relations": {"nodes": nodes}}}}


class TestCreateBlocksRelation(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)

    async def run_relation(self, *responses: dict[str, Any]) -> None:
        self.responses.extend(responses)
        await ActivityEnvironment().run(
            self.activities.create_blocks_relation, BlocksRelationRequest("a", "b")
        )

    def variables(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)["variables"]

    async def test_creates_blocks_relation(self) -> None:
        await self.run_relation(
            blocker_relations(), {"data": {"issueRelationCreate": {"success": True}}}
        )
        self.assertEqual(self.variables(0), {"id": "a"})
        self.assertEqual(
            self.variables(1)["input"], {"issueId": "a", "relatedIssueId": "b", "type": "blocks"}
        )

    async def test_existing_blocks_relation_is_not_duplicated(self) -> None:
        await self.run_relation(blocker_relations(("blocks", "b")))
        self.assertEqual(len(self.requests), 1)

    async def test_other_relation_type_does_not_count(self) -> None:
        await self.run_relation(
            blocker_relations(("related", "b"), ("blocks", "c")),
            {"data": {"issueRelationCreate": {"success": True}}},
        )
        self.assertEqual(len(self.requests), 2)

    async def test_unsuccessful_relation_is_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_relation(
                blocker_relations(), {"data": {"issueRelationCreate": {"success": False}}}
            )
        self.assertFalse(ctx.exception.non_retryable)


class TestAttachLink(unittest.IsolatedAsyncioTestCase):
    URL = "https://github.com/acme/app/tree/factory/ENG-12"
    REQUEST = AttachLinkRequest("issue-1", URL, "factory/ENG-12", "acme/app")

    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)

    async def run_attach(self, *responses: dict[str, Any]) -> None:
        self.responses.extend(responses)
        await ActivityEnvironment().run(self.activities.attach_link, self.REQUEST)

    async def test_attach_link_creates(self) -> None:
        await self.run_attach(
            {"data": {"issue": {"attachments": {"nodes": []}}}},
            {"data": {"attachmentCreate": {"success": True}}},
        )
        self.assertEqual(len(self.requests), 2)
        variables = json.loads(self.requests[1].content)["variables"]
        self.assertEqual(
            variables["input"],
            {
                "issueId": "issue-1",
                "url": self.URL,
                "title": "factory/ENG-12",
                "subtitle": "acme/app",
            },
        )

    async def test_attach_link_existing_url_skips_mutation(self) -> None:
        await self.run_attach({"data": {"issue": {"attachments": {"nodes": [{"url": self.URL}]}}}})
        self.assertEqual(len(self.requests), 1)

    async def test_attach_link_issue_not_found_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_attach({"data": {"issue": None}})
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(len(self.requests), 1)

    async def test_attach_link_unsuccessful_raises(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_attach(
                {"data": {"issue": {"attachments": {"nodes": []}}}},
                {"data": {"attachmentCreate": {"success": False}}},
            )
        self.assertFalse(ctx.exception.non_retryable)


def blocker_rel(identifier: str, state_type: str, rel_type: str = "blocks") -> dict[str, Any]:
    return {
        "type": rel_type,
        "issue": {
            "identifier": identifier,
            "title": f"título {identifier}",
            "url": f"https://linear.app/x/issue/{identifier}",
            "completedAt": "2026-01-01T00:00:00Z" if state_type == "completed" else None,
            "state": {"name": state_type.title(), "type": state_type},
        },
    }


def relations_response(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    return {"data": {"issue": {"inverseRelations": {"nodes": nodes}}}}


class TestUnfinishedBlockers(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        client = LinearClient("lin-key", transport=httpx.MockTransport(handler))
        self.activities = LinearActivities(client)

    async def run_activity(self, issue_id: str, response: dict[str, Any]) -> Any:
        self.responses.append(response)
        return await ActivityEnvironment().run(self.activities.unfinished_blockers, issue_id)

    async def test_returns_open_blockers(self) -> None:
        blockers = await self.run_activity(
            "issue-1",
            relations_response([blocker_rel("ENG-1", "started"), blocker_rel("ENG-2", "completed")]),
        )
        self.assertEqual([b.identifier for b in blockers], ["ENG-1"])
        body = json.loads(self.requests[0].content)
        self.assertEqual(body["variables"], {"id": "issue-1"})

    async def test_ignores_relations_where_issue_is_the_blocker(self) -> None:
        await self.run_activity("issue-1", relations_response([]))
        query = json.loads(self.requests[0].content)["query"]
        self.assertIn("inverseRelations(first: 20)", query)
        self.assertNotIn("relatedIssue", query)

    async def test_missing_issue_is_non_retryable(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            await self.run_activity("issue-1", {"data": {"issue": None}})
        self.assertTrue(ctx.exception.non_retryable)


if __name__ == "__main__":
    unittest.main()
