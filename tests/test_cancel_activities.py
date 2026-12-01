import unittest
from types import SimpleNamespace
from unittest import mock

from temporalio.api.enums.v1 import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import ActivityEnvironment

from software_factory.orchestration import cancel_activities
from software_factory.orchestration.cancel_activities import CancelActivities

RUNNING = WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_RUNNING
COMPLETED = WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_COMPLETED
CANCELED = WorkflowExecutionStatus.WORKFLOW_EXECUTION_STATUS_CANCELED


def _rpc(code):
    return RPCError("erro", code, b"")


class FakeHandle:
    def __init__(self, statuses):
        # None = inexistente; o último status se repete
        self.statuses = list(statuses)
        self.describes = 0
        self.cancels = 0

    async def describe(self):
        self.describes += 1
        status = self.statuses[min(self.describes, len(self.statuses)) - 1]
        if status is None:
            raise _rpc(RPCStatusCode.NOT_FOUND)
        if isinstance(status, Exception):
            raise status
        return SimpleNamespace(status=status)

    async def cancel(self):
        self.cancels += 1


class FakeClient:
    def __init__(self, handles):
        self.handles = handles

    def get_workflow_handle(self, workflow_id):
        return self.handles.get(workflow_id) or FakeHandle([None])


class StopIssueWorkflowsTest(unittest.IsolatedAsyncioTestCase):
    async def _run(self, handles):
        env = ActivityEnvironment()
        beats = []
        env.on_heartbeat = lambda *a: beats.append(a)
        activities = CancelActivities(FakeClient(handles))
        result = await env.run(activities.stop_issue_workflows, "issue-1")
        return result, beats

    async def test_cancels_only_running(self):
        implement = FakeHandle([RUNNING, CANCELED])
        review = FakeHandle([COMPLETED])
        with mock.patch.object(cancel_activities, "STOP_POLL_INTERVAL_S", 0):
            result, _ = await self._run(
                {"implement-issue-issue-1": implement, "review-issue-issue-1": review}
            )
        self.assertEqual(result, ["implement-issue-issue-1"])
        self.assertEqual(implement.cancels, 1)
        self.assertEqual(review.cancels, 0)

    async def test_waits_until_closed(self):
        implement = FakeHandle([RUNNING, RUNNING, RUNNING, CANCELED])
        with mock.patch.object(cancel_activities, "STOP_POLL_INTERVAL_S", 0):
            result, beats = await self._run({"implement-issue-issue-1": implement})
        self.assertEqual(result, ["implement-issue-issue-1"])
        self.assertEqual(implement.describes, 4)
        self.assertEqual(len(beats), 2)

    async def test_nothing_running(self):
        handles = {
            f"{p}-issue-1": FakeHandle([None]) for p in ("plan-issue", "implement-issue", "review-issue")
        }
        result, _ = await self._run(handles)
        self.assertEqual(result, [])
        self.assertTrue(all(h.cancels == 0 for h in handles.values()))

    async def test_cancel_of_closed_workflow_is_ignored(self):
        implement = FakeHandle([RUNNING, COMPLETED])
        async def cancel():
            raise _rpc(RPCStatusCode.NOT_FOUND)
        implement.cancel = cancel
        with mock.patch.object(cancel_activities, "STOP_POLL_INTERVAL_S", 0):
            result, _ = await self._run({"implement-issue-issue-1": implement})
        # Fechou sozinho entre o describe e o cancel: não foi interrompido pelo cancelamento.
        self.assertEqual(result, [])

    async def test_other_rpc_error_propagates(self):
        plan = FakeHandle([_rpc(RPCStatusCode.UNAVAILABLE)])
        with self.assertRaises(RPCError):
            await self._run({"plan-issue-issue-1": plan})


if __name__ == "__main__":
    unittest.main()
