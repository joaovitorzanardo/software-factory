import json
import os
import tempfile
import time
import unittest
from datetime import UTC, datetime

import httpx
from fastapi.testclient import TestClient
from temporalio.client import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode

from software_factory.api import create_private_app
from software_factory.config import Settings
from software_factory.http_auth import make_session_cookie
from software_factory.linear.actions import UI_FOOTER, action_comment_id
from software_factory.linear.client import LinearClient
from software_factory.orchestration.models import EventKind
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui.http_api import UiBackend
from tests.ui_fixtures import (
    FakeVisibilityClient,
    fake_execution,
    issue_snapshot,
    question_event,
    seed,
)

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
RUNNING = WorkflowExecutionStatus.RUNNING
COMPLETED = WorkflowExecutionStatus.COMPLETED

COMMENT_ABSENT = {"data": {"issue": {"comments": {"nodes": []}}}}
COMMENT_PRESENT = {"data": {"issue": {"comments": {"nodes": [{"id": "x"}]}}}}
COMMENT_CREATED = {"data": {"commentCreate": {"success": True, "comment": {"id": "x"}}}}
SHA = "a" * 40


def running(workflow_id: str, stage: str):
    return fake_execution(
        workflow_id, status=RUNNING, stage=stage, start=datetime(2026, 12, 5, 9, tzinfo=UTC)
    )


class ActionsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.db = os.path.join(tmp.name, "token_usage.db")
        self.linear_responses: list = []
        self.linear_requests: list[dict] = []
        self.temporal = FakeVisibilityClient([running("implement-issue-abc", "implement")])
        self.with_linear = True
        self.linear_key: str | None = None
        self.api_key = "lin_api_SECRET_TEST"
        seed(
            self.db,
            issues=[issue_snapshot("abc", "PER-1")],
            events=[question_event("q1", "abc", workflow_id="implement-issue-abc")],
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.linear_requests.append(json.loads(request.content))
        item = self.linear_responses.pop(0)
        if isinstance(item, int):
            return httpx.Response(item, json={"errors": [{"message": "nope"}]})
        return httpx.Response(200, json=item)

    def linear_input(self, index: int) -> dict:
        return self.linear_requests[index]["variables"]["input"]

    def client(self) -> TestClient:
        settings = Settings(
            linear_webhook_secret="s",
            api_token=TOKEN,
            token_usage_db=os.path.join(self.dir, "providers.db"),
            linear_api_key=self.linear_key,
        )
        backend = UiBackend(
            db_path=self.db,
            log_dir=os.path.join(self.dir, "logs"),
            temporal_ui_url="http://ui:8233",
            webhook_store=WebhookStore(self.db),
        )
        linear = (
            LinearClient(self.api_key, transport=httpx.MockTransport(self.handler))
            if self.with_linear
            else None
        )
        app = create_private_app(
            settings, temporal_client=self.temporal, ui_backend=backend, linear_client=linear
        )
        return TestClient(app)

    def post(self, path: str, body=None, headers=AUTH, raw: bytes | None = None):
        if raw is not None:
            return self.client().post(path, content=raw, headers=headers)
        return self.client().post(path, json=body, headers=headers)


class AnswerTest(ActionsTestCase):
    URL = "/api/executions/PER-1/answer"

    def test_answer_posta_reply_no_thread(self):
        self.linear_responses = [COMMENT_ABSENT, COMMENT_CREATED]
        r = self.post(self.URL, {"text": "  use o caminho A "})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "posted")
        sent = self.linear_input(1)
        self.assertEqual(sent["parentId"], "c-q1")
        self.assertEqual(sent["issueId"], "abc")
        self.assertEqual(sent["body"], "use o caminho A" + UI_FOOTER)
        self.assertEqual(sent["id"], action_comment_id("answer", "c-q1"))
        self.assertEqual(r.json()["comment_id"], sent["id"])

    def test_answer_segundo_clique_nao_posta(self):
        self.linear_responses = [COMMENT_PRESENT]
        r = self.post(self.URL, {"text": "outro texto"})
        self.assertEqual(r.json()["status"], "already_posted")
        self.assertEqual(len(self.linear_requests), 1)

    def test_answer_sem_pergunta_aberta_409(self):
        seed(
            self.db,
            events=[question_event("a1", "abc", kind=EventKind.ANSWER.value, question_key="q1")],
        )
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.linear_requests, [])

    def test_answer_workflow_parado_recusa(self):
        self.temporal = FakeVisibilityClient(
            [fake_execution("implement-issue-abc", status=COMPLETED, stage="implement")]
        )
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.linear_requests, [])

    def test_answer_pergunta_orfa_de_run_anterior_recusa(self):
        # terminate + restart: a pergunta q1 ficou aberta no run "r1"; o run "new" não perguntou nada
        self.temporal = FakeVisibilityClient(
            [
                fake_execution(
                    "implement-issue-abc",
                    run_id="new",
                    status=RUNNING,
                    stage="implement",
                    start=datetime(2026, 12, 5, 9, tzinfo=UTC),
                )
            ]
        )
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.linear_requests, [])

    def test_answer_pergunta_sensivel_recusa(self):
        seed(
            self.db,
            events=[
                question_event(
                    "q2", "abc", workflow_id="implement-issue-abc",
                    reason="sensitive_merge", sha=SHA,
                    created_at="2026-12-05T11:00:00+00:00",
                )
            ],
        )
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("/approve-merge", r.json()["detail"])
        self.assertEqual(self.linear_requests, [])

    def test_answer_usa_pergunta_mais_recente(self):
        seed(
            self.db,
            events=[
                question_event(
                    "q2", "abc", workflow_id="plan-issue-abc",
                    created_at="2026-12-05T11:00:00+00:00",
                )
            ],
        )
        self.temporal = FakeVisibilityClient(
            [running("implement-issue-abc", "implement"), running("plan-issue-abc", "plan")]
        )
        self.linear_responses = [COMMENT_ABSENT, COMMENT_CREATED]
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.linear_input(1)["parentId"], "c-q2")

    def test_answer_corpo_invalido(self):
        cases = [
            {"raw": b"x"},
            {"body": {}},
            {"body": {"text": 1}},
            {"body": {"text": "  "}},
            {"body": {"text": "a" * 10001}},
        ]
        for case in cases:
            with self.subTest(case=case):
                r = self.post(self.URL, case.get("body"), raw=case.get("raw"))
                self.assertEqual(r.status_code, 422)
                self.assertEqual(r.json()["detail"], 'corpo inválido: envie {"text": "..."}')
        self.assertEqual(self.linear_requests, [])

    def test_answer_issue_inexistente_404(self):
        r = self.post("/api/executions/PER-99/answer", {"text": "x"})
        self.assertEqual(r.status_code, 404)

    def test_answer_sem_linear_key_503(self):
        self.with_linear = False
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 503)
        self.assertIn("LINEAR_API_KEY", r.json()["detail"])

    def test_answer_temporal_fora_503(self):
        self.temporal = FakeVisibilityClient(
            error=RPCError("fora", RPCStatusCode.UNAVAILABLE, b"")
        )
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 503)

    def test_answer_linear_falha_502(self):
        self.linear_responses = [401]
        r = self.post(self.URL, {"text": "x"})
        self.assertEqual(r.status_code, 502)
        self.assertTrue(r.json()["detail"].startswith("Linear: "))
        self.assertNotIn("SECRET_TEST", r.text)

    def test_answer_cookie_sem_cabecalho_403(self):
        cookie = make_session_cookie(TOKEN, time.time())
        client = self.client()
        r = client.post(self.URL, json={"text": "x"}, cookies={"factory_session": cookie})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.linear_requests, [])

    def test_answer_sem_auth_401(self):
        r = self.post(self.URL, {"text": "x"}, headers={})
        self.assertEqual(r.status_code, 401)


class ApproveMergeTest(ActionsTestCase):
    URL = "/api/executions/PER-1/approve-merge"

    def setUp(self) -> None:
        super().setUp()
        seed(
            self.db,
            events=[
                question_event(
                    "q2", "abc", workflow_id="review-issue-abc", reason="sensitive_merge",
                    sha=SHA, files=("CLAUDE.md",), created_at="2026-12-05T11:00:00+00:00",
                )
            ],
        )
        self.temporal = FakeVisibilityClient([running("review-issue-abc", "review")])

    def test_approve_posta_confirmacao_presa_ao_sha(self):
        self.linear_responses = [COMMENT_ABSENT, COMMENT_CREATED]
        r = self.post(self.URL, {"sha": SHA})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(
            r.json(),
            {
                "status": "posted",
                "comment_id": action_comment_id("approve-merge", "c-q2", SHA),
                "sha": SHA,
            },
        )
        self.assertEqual(self.linear_input(1)["body"], f"Confirmo o merge do sha `{SHA}`." + UI_FOOTER)
        self.assertEqual(self.linear_input(1)["parentId"], "c-q2")

    def test_approve_sha_diferente_recusa(self):
        r = self.post(self.URL, {"sha": "b" * 40})
        self.assertEqual(r.status_code, 409)
        self.assertIn(SHA, r.json()["detail"])
        self.assertEqual(self.linear_requests, [])

    def test_approve_sha_abreviado_recusa(self):
        r = self.post(self.URL, {"sha": "a" * 12})
        self.assertEqual(r.status_code, 409)

    def test_approve_sha_maiusculo_aceita(self):
        self.linear_responses = [COMMENT_ABSENT, COMMENT_CREATED]
        r = self.post(self.URL, {"sha": " " + "A" * 40 + " "})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["sha"], SHA)

    def test_approve_sem_pergunta_sensivel_409(self):
        self.temporal = FakeVisibilityClient([running("implement-issue-abc", "implement")])
        seed(self.db, events=[question_event("q3", "abc", workflow_id="implement-issue-abc",
                                             created_at="2026-12-05T12:00:00+00:00")])
        r = self.post(self.URL, {"sha": SHA})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"], "não há confirmação de merge sensível pendente")

    def test_approve_segundo_clique_nao_posta(self):
        self.linear_responses = [COMMENT_PRESENT]
        r = self.post(self.URL, {"sha": SHA})
        self.assertEqual(r.json()["status"], "already_posted")
        self.assertEqual(len(self.linear_requests), 1)

    def test_approve_corpo_invalido(self):
        r = self.post(self.URL, {"sha": 1})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], 'corpo inválido: envie {"sha": "..."}')


def states_response(current: str, names=("To Do", "In Progress", "Paused", "Canceled")) -> dict:
    nodes = [{"id": "state-" + n.lower().replace(" ", "-"), "name": n} for n in names]
    return {
        "data": {"issue": {"state": {"id": "x", "name": current}, "team": {"states": {"nodes": nodes}}}}
    }


UPDATE_OK = {"data": {"issueUpdate": {"success": True}}}


class StopTest(ActionsTestCase):
    URL = "/api/executions/PER-1/stop"

    def linear_variables(self, index: int) -> dict:
        return self.linear_requests[index]["variables"]

    def test_stop_move_para_paused(self):
        self.linear_responses = [states_response("In Progress"), UPDATE_OK]
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"status": "paused"})
        self.assertEqual(self.linear_variables(1), {"id": "abc", "stateId": "state-paused"})

    def test_stop_ja_pausada(self):
        self.temporal = FakeVisibilityClient(
            error=RPCError("fora", RPCStatusCode.UNAVAILABLE, b"")
        )
        self.linear_responses = [states_response("paused")]
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"status": "already_paused"})
        self.assertEqual(len(self.linear_requests), 1)

    def test_stop_sem_execucao_rodando_409(self):
        self.temporal = FakeVisibilityClient(
            [fake_execution("implement-issue-abc", status=COMPLETED, stage="implement")]
        )
        self.linear_responses = [states_response("In Progress")]
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"], "nenhuma execução rodando para esta issue")
        self.assertEqual(len(self.linear_requests), 1)

    def test_stop_status_paused_inexistente_409(self):
        self.temporal = FakeVisibilityClient(
            error=RPCError("fora", RPCStatusCode.UNAVAILABLE, b"")
        )
        self.linear_responses = [states_response("In Progress", ("To Do", "In Progress"))]
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 409)
        self.assertIn("não existe no time", r.json()["detail"])
        self.assertEqual(len(self.linear_requests), 1)

    def test_stop_nunca_usa_status_de_cancelamento(self):
        self.linear_responses = [states_response("In Progress"), UPDATE_OK]
        self.post(self.URL)
        self.assertEqual(self.linear_variables(1)["stateId"], "state-paused")
        self.assertNotEqual(self.linear_variables(1)["stateId"], "state-canceled")

    def test_stop_issue_inexistente_404(self):
        r = self.post("/api/executions/PER-99/stop")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.linear_requests, [])

    def test_stop_sem_linear_key_503(self):
        self.with_linear = False
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 503)
        self.assertIn("LINEAR_API_KEY", r.json()["detail"])

    def test_stop_temporal_fora_503(self):
        self.temporal = FakeVisibilityClient(
            error=RPCError("fora", RPCStatusCode.UNAVAILABLE, b"")
        )
        self.linear_responses = [states_response("In Progress")]
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(len(self.linear_requests), 1)

    def test_stop_linear_falha_502(self):
        self.linear_responses = [500]
        r = self.post(self.URL)
        self.assertEqual(r.status_code, 502)
        self.assertTrue(r.json()["detail"].startswith("Linear: "))
        self.assertNotIn("SECRET_TEST", r.text)

    def test_stop_cookie_sem_cabecalho_403(self):
        cookie = make_session_cookie(TOKEN, time.time())
        r = self.client().post(self.URL, cookies={"factory_session": cookie})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.linear_requests, [])


if __name__ == "__main__":
    unittest.main()
