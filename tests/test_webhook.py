import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from temporalio.service import RPCError, RPCStatusCode
from temporalio.exceptions import WorkflowAlreadyStartedError

from software_factory.api import create_app
from software_factory.config import Settings
from software_factory.orchestration.cancel_workflow import CancelIssueWorkflow
from software_factory.orchestration.implement_workflow import ImplementIssueWorkflow
from software_factory.orchestration.models import HumanAnswer
from software_factory.orchestration.pause_workflow import PauseIssueWorkflow
from software_factory.orchestration.review_workflow import ReviewIssueWorkflow
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.orchestration.workflow import PlanIssueWorkflow
from tests.payloads import (
    BACKLOG,
    CANCELED,
    DOCS,
    DONE,
    FEATURE,
    PAUSED,
    TODO,
    comment_payload,
    issue_payload,
)
from tests.test_signature import SECRET, sign


def now_ms() -> int:
    return int(time.time() * 1000)


class FakeTemporalClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.started: list[tuple[tuple, dict]] = []
        self.signals: list[tuple[str, object, object]] = []
        self.signal_error: Exception | None = None
        self.signal_errors: dict[str, Exception] = {}

    def get_workflow_handle(self, workflow_id: str) -> "FakeHandle":
        return FakeHandle(self, workflow_id)

    async def start_workflow(self, *args, **kwargs) -> None:
        self.started.append((args, kwargs))
        if self.error:
            raise self.error


class FakeHandle:
    def __init__(self, client: FakeTemporalClient, workflow_id: str) -> None:
        self.client = client
        self.workflow_id = workflow_id

    async def signal(self, signal, arg) -> None:
        if self.client.signal_error:
            raise self.client.signal_error
        if self.workflow_id in self.client.signal_errors:
            raise self.client.signal_errors[self.workflow_id]
        self.client.signals.append((self.workflow_id, signal, arg))


class TestLinearWebhook(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = str(Path(self._tmp.name) / "t.db")
        self.temporal = FakeTemporalClient()
        self.client = self.make_client(self.temporal)

    def make_client(self, temporal: FakeTemporalClient) -> TestClient:
        settings = Settings(linear_webhook_secret=SECRET, token_usage_db=self.db)
        return TestClient(create_app(settings, temporal_client=temporal))

    def last_webhook(self):
        return WebhookStore(self.db).last_received()

    def test_valid_webhook_records_time_even_when_ignored(self) -> None:
        payload = issue_payload(labels=[FEATURE], state=BACKLOG, webhook_timestamp=now_ms())
        response = self.post(json.dumps(payload).encode())
        self.assertEqual(response.json(), {"status": "ignored"})
        self.assertIsNotNone(self.last_webhook())

    def test_invalid_signature_does_not_record(self) -> None:
        self.assertEqual(self.post(self.accepted_body(), signature="deadbeef").status_code, 401)
        self.assertIsNone(self.last_webhook())

    def test_stale_timestamp_does_not_record(self) -> None:
        body = json.dumps(
            issue_payload(labels=[FEATURE], webhook_timestamp=now_ms() - 120_000)
        ).encode()
        self.assertEqual(self.post(body).status_code, 400)
        self.assertIsNone(self.last_webhook())

    def test_webhook_sem_autenticacao_com_token_configurado(self) -> None:
        settings = Settings(linear_webhook_secret=SECRET, token_usage_db=self.db, api_token="t" * 32)
        client = TestClient(create_app(settings, temporal_client=self.temporal))
        body = self.accepted_body()
        response = client.post("/webhooks/linear", content=body, headers=self.headers(body))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/health").status_code, 200)

    def test_record_failure_does_not_change_response(self) -> None:
        with mock.patch.object(
            WebhookStore, "touch", side_effect=sqlite3.OperationalError("disk I/O error")
        ), self.assertLogs("software_factory.linear.webhook", "WARNING"):
            response = self.post(self.accepted_body())
        self.assertEqual(response.json(), {"status": "accepted"})

    def accepted_body(self) -> bytes:
        return json.dumps(issue_payload(labels=[FEATURE], webhook_timestamp=now_ms())).encode()

    def headers(self, body: bytes, signature: str | None = "auto") -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Linear-Delivery": "delivery-1"}
        if signature == "auto":
            signature = sign(body)
        if signature is not None:
            headers["Linear-Signature"] = signature
        return headers

    def post(self, body: bytes, signature: str | None = "auto"):
        return self.client.post(
            "/webhooks/linear", content=body, headers=self.headers(body, signature)
        )

    def test_health(self) -> None:
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_missing_signature(self) -> None:
        body = json.dumps(issue_payload(labels=[FEATURE], webhook_timestamp=now_ms())).encode()
        self.assertEqual(self.post(body, signature=None).status_code, 401)

    def test_invalid_signature(self) -> None:
        body = json.dumps(issue_payload(labels=[FEATURE], webhook_timestamp=now_ms())).encode()
        self.assertEqual(self.post(body, signature="deadbeef").status_code, 401)

    def test_invalid_json(self) -> None:
        self.assertEqual(self.post(b"{nope").status_code, 400)

    def test_stale_timestamp(self) -> None:
        body = json.dumps(
            issue_payload(labels=[FEATURE], webhook_timestamp=now_ms() - 120_000)
        ).encode()
        self.assertEqual(self.post(body).status_code, 400)

    def test_ignored(self) -> None:
        body = json.dumps(issue_payload(labels=[DOCS], webhook_timestamp=now_ms())).encode()
        with mock.patch("software_factory.linear.webhook.handle_issue") as handler:
            response = self.post(body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ignored"})
        handler.assert_not_called()
        self.assertEqual(self.temporal.started, [])

    def test_accepted_starts_workflow(self) -> None:
        response = self.post(self.accepted_body())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        issue_input = args[1]
        self.assertEqual(issue_input.identifier, "ENG-12")
        self.assertEqual(kwargs["id"], f"plan-issue-{issue_input.issue_id}")
        self.assertEqual(kwargs["task_queue"], "software-factory")

    def in_progress_body(self, labels, updated_from) -> bytes:
        payload = issue_payload(
            "update",
            labels=labels,
            updated_from=updated_from,
            state={"id": "s1", "name": "In Progress"},
            webhook_timestamp=now_ms(),
        )
        return json.dumps(payload).encode()

    def test_in_progress_starts_implement_workflow(self) -> None:
        response = self.post(self.in_progress_body([FEATURE], {"stateId": "s-old"}))
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertIs(args[0], ImplementIssueWorkflow.run)
        self.assertEqual(kwargs["id"], "implement-issue-issue-uuid")
        self.assertEqual(args[1].identifier, "ENG-12")

    def test_in_review_starts_review_workflow(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"stateId": "s-old"},
            state={"id": "s3", "name": "In Review"},
            webhook_timestamp=now_ms(),
        )
        response = self.post(json.dumps(payload).encode())
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertIs(args[0], ReviewIssueWorkflow.run)
        self.assertEqual(kwargs["id"], "review-issue-issue-uuid")
        self.assertEqual(args[1].identifier, "ENG-12")

    def test_label_added_and_in_progress_starts_plan(self) -> None:
        response = self.post(
            self.in_progress_body([FEATURE], {"labelIds": [], "stateId": "s-old"})
        )
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertIs(args[0], PlanIssueWorkflow.run)
        self.assertTrue(kwargs["id"].startswith("plan-issue-"))

    def test_entered_todo_starts_plan_workflow(self) -> None:
        payload = issue_payload(
            "update",
            labels=[FEATURE],
            updated_from={"stateId": BACKLOG["id"]},
            state=TODO,
            webhook_timestamp=now_ms(),
        )
        response = self.post(json.dumps(payload).encode())
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertIs(args[0], PlanIssueWorkflow.run)
        self.assertEqual(kwargs["id"], "plan-issue-issue-uuid")

    def test_create_in_backlog_is_ignored(self) -> None:
        payload = issue_payload(labels=[FEATURE], state=BACKLOG, webhook_timestamp=now_ms())
        response = self.post(json.dumps(payload).encode())
        self.assertEqual(response.json(), {"status": "ignored"})
        self.assertEqual(self.temporal.started, [])

    def test_in_progress_without_label_is_ignored(self) -> None:
        response = self.post(self.in_progress_body([DOCS], {"stateId": "s-old"}))
        self.assertEqual(response.json(), {"status": "ignored"})
        self.assertEqual(self.temporal.started, [])

    def test_already_started(self) -> None:
        temporal = FakeTemporalClient(WorkflowAlreadyStartedError("plan-issue-x", "PlanIssueWorkflow"))
        body = self.accepted_body()
        response = self.make_client(temporal).post(
            "/webhooks/linear", content=body, headers=self.headers(body)
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "duplicate"})

    def test_temporal_unavailable(self) -> None:
        temporal = FakeTemporalClient(RuntimeError("conexão recusada"))
        body = self.accepted_body()
        response = self.make_client(temporal).post(
            "/webhooks/linear", content=body, headers=self.headers(body)
        )
        self.assertEqual(response.status_code, 503)


    def post_comment(self, **kwargs):
        body = json.dumps(comment_payload(webhook_timestamp=now_ms(), **kwargs)).encode()
        return self.post(body)

    def test_reply_signals_implement_and_review_workflows(self) -> None:
        response = self.post_comment()
        self.assertEqual(response.json(), {"status": "accepted"})
        answer = HumanAnswer("question-1", "comment-1", "Use bcrypt")
        self.assertEqual(
            self.temporal.signals,
            [
                ("plan-issue-issue-uuid", PlanIssueWorkflow.human_answer, answer),
                ("implement-issue-issue-uuid", ImplementIssueWorkflow.human_answer, answer),
                ("review-issue-issue-uuid", ReviewIssueWorkflow.human_answer, answer),
            ],
        )

    def test_reply_signals_review_workflow_when_implement_not_found(self) -> None:
        not_found = RPCError("not found", RPCStatusCode.NOT_FOUND, b"")
        self.temporal.signal_errors = {
            "plan-issue-issue-uuid": not_found,
            "implement-issue-issue-uuid": not_found,
        }
        response = self.post_comment()
        self.assertEqual(response.json(), {"status": "accepted"})
        ((wf_id, signal, _),) = self.temporal.signals
        self.assertEqual(wf_id, "review-issue-issue-uuid")
        self.assertEqual(signal, ReviewIssueWorkflow.human_answer)

    def test_reply_without_any_workflow_is_ignored(self) -> None:
        not_found = RPCError("not found", RPCStatusCode.NOT_FOUND, b"")
        self.temporal.signal_errors = {
            "plan-issue-issue-uuid": not_found,
            "implement-issue-issue-uuid": not_found,
            "review-issue-issue-uuid": not_found,
        }
        response = self.post_comment()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ignored"})

    def test_reply_with_temporal_down_is_503(self) -> None:
        self.temporal.signal_error = RuntimeError("down")
        self.assertEqual(self.post_comment().status_code, 503)

    def test_top_level_comment_is_ignored(self) -> None:
        response = self.post_comment(parent_id=None)
        self.assertEqual(response.json(), {"status": "ignored"})
        self.assertEqual(self.temporal.signals, [])

    def done_body(self) -> bytes:
        payload = issue_payload(
            "update", updated_from={"stateId": "s-x"}, state=DONE, webhook_timestamp=now_ms()
        )
        return json.dumps(payload).encode()

    def test_completed_starts_unblock_workflow(self) -> None:
        response = self.post(self.done_body())
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertEqual(args[1].issue_id, "issue-uuid")
        self.assertEqual(args[1].trigger_labels, ("bug", "feature"))
        self.assertEqual(kwargs["id"], "unblock-dependents-issue-uuid")

    def test_completed_with_unblock_running_is_duplicate(self) -> None:
        temporal = FakeTemporalClient(
            WorkflowAlreadyStartedError("unblock-dependents-issue-uuid", "UnblockDependentsWorkflow")
        )
        body = self.done_body()
        response = self.make_client(temporal).post(
            "/webhooks/linear", content=body, headers=self.headers(body)
        )
        self.assertEqual(response.json(), {"status": "duplicate"})

    def test_completed_with_temporal_down_is_503(self) -> None:
        temporal = FakeTemporalClient(RuntimeError("down"))
        body = self.done_body()
        response = self.make_client(temporal).post(
            "/webhooks/linear", content=body, headers=self.headers(body)
        )
        self.assertEqual(response.status_code, 503)

    def canceled_body(self, labels=None, updated_from=None) -> bytes:
        payload = issue_payload(
            "update",
            [FEATURE] if labels is None else labels,
            updated_from or {"stateId": "s-progress"},
            state=CANCELED,
            webhook_timestamp=now_ms(),
        )
        return json.dumps(payload).encode()

    def post_to(self, temporal: FakeTemporalClient, body: bytes):
        return self.make_client(temporal).post(
            "/webhooks/linear", content=body, headers=self.headers(body)
        )

    def test_canceled_starts_cancel_workflow(self) -> None:
        response = self.post(self.canceled_body())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertIs(args[0], CancelIssueWorkflow.run)
        self.assertEqual(args[1].issue_id, "issue-uuid")
        self.assertEqual(kwargs["id"], "cancel-issue-issue-uuid")

    def test_canceled_with_label_added_cancels(self) -> None:
        body = self.canceled_body(updated_from={"stateId": "s-progress", "labelIds": []})
        self.assertEqual(self.post(body).json(), {"status": "accepted"})
        ((_, kwargs),) = self.temporal.started
        self.assertEqual(kwargs["id"], "cancel-issue-issue-uuid")

    def test_canceled_duplicate(self) -> None:
        temporal = FakeTemporalClient(
            WorkflowAlreadyStartedError("cancel-issue-issue-uuid", "CancelIssueWorkflow")
        )
        response = self.post_to(temporal, self.canceled_body())
        self.assertEqual(response.json(), {"status": "duplicate"})

    def test_canceled_temporal_down_is_503(self) -> None:
        response = self.post_to(FakeTemporalClient(RuntimeError("down")), self.canceled_body())
        self.assertEqual(response.status_code, 503)

    def test_canceled_without_label_is_ignored(self) -> None:
        response = self.post(self.canceled_body(labels=[]))
        self.assertEqual(response.json(), {"status": "ignored"})
        self.assertEqual(self.temporal.started, [])

    def paused_body(self, labels=None, updated_from=None) -> bytes:
        payload = issue_payload(
            "update",
            [FEATURE] if labels is None else labels,
            updated_from or {"stateId": "s-progress"},
            state=PAUSED,
            webhook_timestamp=now_ms(),
        )
        return json.dumps(payload).encode()

    def test_paused_starts_pause_workflow(self) -> None:
        response = self.post(self.paused_body())
        self.assertEqual(response.json(), {"status": "accepted"})
        ((args, kwargs),) = self.temporal.started
        self.assertIs(args[0], PauseIssueWorkflow.run)
        self.assertEqual(args[1].issue_id, "issue-uuid")
        self.assertEqual(kwargs["id"], "pause-issue-issue-uuid")

    def test_paused_with_label_added_pauses(self) -> None:
        # Pausa vence o planejamento (label adicionada no mesmo evento).
        body = self.paused_body(updated_from={"stateId": "s-progress", "labelIds": []})
        self.assertEqual(self.post(body).json(), {"status": "accepted"})
        ((args, _),) = self.temporal.started
        self.assertIs(args[0], PauseIssueWorkflow.run)

    def test_paused_duplicate(self) -> None:
        temporal = FakeTemporalClient(
            WorkflowAlreadyStartedError("pause-issue-issue-uuid", "PauseIssueWorkflow")
        )
        self.assertEqual(self.post_to(temporal, self.paused_body()).json(), {"status": "duplicate"})

    def test_paused_temporal_down_is_503(self) -> None:
        response = self.post_to(FakeTemporalClient(RuntimeError("down")), self.paused_body())
        self.assertEqual(response.status_code, 503)

    def test_paused_without_label_is_ignored(self) -> None:
        response = self.post(self.paused_body(labels=[]))
        self.assertEqual(response.json(), {"status": "ignored"})
        self.assertEqual(self.temporal.started, [])

    def test_canceled_state_named_paused_cancels(self) -> None:
        # Cancelamento vem antes da pausa na ordem de despacho.
        payload = issue_payload(
            "update",
            [FEATURE],
            {"stateId": "s-progress"},
            state={"id": "s-x", "name": "Paused", "type": "canceled"},
            webhook_timestamp=now_ms(),
        )
        self.post(json.dumps(payload).encode())
        ((args, _),) = self.temporal.started
        self.assertIs(args[0], CancelIssueWorkflow.run)


if __name__ == "__main__":
    unittest.main()
