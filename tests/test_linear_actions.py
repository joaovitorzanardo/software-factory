import json
import unittest
import uuid
from typing import Any

import httpx
from temporalio.exceptions import ApplicationError

from software_factory.linear.actions import (
    IssueStates,
    LinearActionError,
    action_comment_id,
    issue_states,
    move_issue_to,
    reply_comment,
)
from software_factory.linear.client import LinearClient

STATES = (
    {"id": "state-todo", "name": "To Do"},
    {"id": "state-progress", "name": "In Progress"},
    {"id": "state-paused", "name": "Paused"},
)
EXISTS = {"data": {"issue": {"comments": {"nodes": [{"id": "id-1"}]}}}}
MISSING = {"data": {"issue": {"comments": {"nodes": []}}}}


class TestLinearActions(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(200, json=self.responses.pop(0))

        self.client = LinearClient("lin-key", transport=httpx.MockTransport(handler))

    def test_action_comment_id_deterministico_e_v4(self) -> None:
        a = action_comment_id("answer", "c-1")
        self.assertEqual(a, action_comment_id("answer", "c-1"))
        self.assertNotEqual(a, action_comment_id("answer", "c-2"))
        self.assertEqual(uuid.UUID(a).version, 4)

    async def test_reply_cria_com_parent(self) -> None:
        self.responses = [
            MISSING,
            {"data": {"commentCreate": {"success": True, "comment": {"id": "x"}}}},
        ]
        self.assertTrue(await reply_comment(self.client, "iss", "c-1", "id-1", "oi"))
        sent = json.loads(self.requests[1].content)["variables"]["input"]
        self.assertEqual(sent, {"id": "id-1", "issueId": "iss", "parentId": "c-1", "body": "oi"})

    async def test_reply_ja_existe_nao_cria(self) -> None:
        self.responses = [EXISTS]
        self.assertFalse(await reply_comment(self.client, "iss", "c-1", "id-1", "oi"))
        self.assertEqual(len(self.requests), 1)

    async def test_reply_criacao_falha_mas_comentario_existe(self) -> None:
        self.responses = [MISSING, {"errors": [{"message": "duplicate id"}]}, EXISTS]
        self.assertFalse(await reply_comment(self.client, "iss", "c-1", "id-1", "oi"))

    async def test_reply_criacao_falha_e_nao_existe_relanca(self) -> None:
        self.responses = [MISSING, {"errors": [{"message": "boom"}]}, MISSING]
        with self.assertRaises(ApplicationError):
            await reply_comment(self.client, "iss", "c-1", "id-1", "oi")

    async def test_issue_states_le_status_atual_e_do_time(self) -> None:
        self.responses = [
            {"data": {"issue": {"state": {"id": "s", "name": "To Do"},
                                "team": {"states": {"nodes": list(STATES)}}}}}
        ]
        result = await issue_states(self.client, "iss")
        self.assertEqual(result, IssueStates("To Do", STATES))

    async def test_issue_states_nao_encontrada(self) -> None:
        self.responses = [{"data": {"issue": None}}]
        with self.assertRaises(LinearActionError):
            await issue_states(self.client, "iss")

    async def test_move_para_paused(self) -> None:
        self.responses = [{"data": {"issueUpdate": {"success": True}}}]
        moved = await move_issue_to(self.client, "iss", IssueStates("In Progress", STATES), "Paused")
        self.assertTrue(moved)
        variables = json.loads(self.requests[0].content)["variables"]
        self.assertEqual(variables, {"id": "iss", "stateId": "state-paused"})

    async def test_move_ja_em_paused_sem_mutation(self) -> None:
        moved = await move_issue_to(self.client, "iss", IssueStates("paused", STATES), "Paused")
        self.assertFalse(moved)
        self.assertEqual(self.requests, [])

    async def test_move_status_inexistente(self) -> None:
        states = tuple(s for s in STATES if s["name"] != "Paused")
        with self.assertRaises(LinearActionError) as ctx:
            await move_issue_to(self.client, "iss", IssueStates("To Do", states), "Paused")
        self.assertIn("'Paused' não existe no time da issue (há: To Do, In Progress)", str(ctx.exception))

    async def test_move_success_falso_levanta(self) -> None:
        self.responses = [{"data": {"issueUpdate": {"success": False}}}]
        with self.assertRaises(ApplicationError):
            await move_issue_to(self.client, "iss", IssueStates("To Do", STATES), "Paused")
