import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from temporalio.client import WorkflowExecutionStatus
from temporalio.common import SearchAttributePair, TypedSearchAttributes

from software_factory.orchestration import issue_state
from software_factory.orchestration.issue_view import (
    HINT_ANSWER,
    HINT_AUTO,
    HINT_NONE,
    HINT_RESTART,
    HINT_RESUME,
    HINT_RETRY,
    RETRY_HINT_UNKNOWN,
    RETRY_HINTS,
    STAGE_DONE,
    STATE_FAILED,
    STATE_IDLE,
    STATE_LEGACY,
    STATE_MERGED,
    STATE_QUEUED,
    STATE_RUNNING,
    STATE_STOPPED,
    STATE_WAITING,
    STEP_DONE,
    STEP_NOT_STARTED,
    STEP_RUNNING,
    Hint,
    StageExecution,
    derive_issue_view,
    retry_hint,
    stage_execution,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 5, hour, minute, tzinfo=timezone.utc)


def execution(stage: str, status: str = "completed", **kwargs) -> StageExecution:
    kwargs.setdefault("started_at", at(9))
    kwargs.setdefault("published", True)
    if status != "running":
        kwargs.setdefault("closed_at", kwargs["started_at"] + timedelta(hours=1))
    return StageExecution(stage=stage, status=status, **kwargs)


def view(*executions: StageExecution):
    return derive_issue_view(executions, NOW)


class DeriveStateTest(unittest.TestCase):
    def test_lista_vazia(self):
        self.assertIsNone(view())

    def test_regras_da_tabela(self):
        cases = [
            (execution("implement", "running", waiting=True, waiting_reason="fix_limit"),
             STATE_WAITING, "implement", Hint(HINT_ANSWER)),
            (execution("implement", "running"), STATE_RUNNING, "implement", Hint(HINT_AUTO)),
            (execution("review", "completed", outcome="merged"), STATE_MERGED, STAGE_DONE, Hint(HINT_NONE)),
            (execution("plan", "completed", outcome="delivered"), STATE_MERGED, STAGE_DONE, Hint(HINT_NONE)),
            (execution("plan", "completed", outcome="blocked"), STATE_QUEUED, "plan", Hint(HINT_AUTO)),
            (execution("review", "completed", outcome="failed"), STATE_FAILED, "review",
             Hint(HINT_RETRY, "In Review")),
            (execution("review", "failed"), STATE_FAILED, "review", Hint(HINT_RETRY, "In Review")),
            (execution("plan", "timed_out"), STATE_FAILED, "plan", Hint(HINT_RETRY, "To Do")),
            (execution("implement", "canceled", outcome="paused"), STATE_STOPPED, "implement",
             Hint(HINT_RESUME, "To Do")),
            (execution("implement", "completed", outcome="stopped"), STATE_STOPPED, "implement",
             Hint(HINT_RESUME, "In Progress")),
            (execution("plan", "canceled"), STATE_STOPPED, "plan", Hint(HINT_RESTART, "To Do")),
            (execution("review", "canceled", outcome="canceled"), STATE_STOPPED, "review",
             Hint(HINT_RESTART, "To Do")),
            (execution("review", "terminated"), STATE_STOPPED, "review", Hint(HINT_RESUME, "In Review")),
            (execution("implement", "completed", outcome="pr_opened"), STATE_IDLE, "implement",
             Hint(HINT_NONE)),
        ]
        for item, state, stage, hint in cases:
            with self.subTest(stage=item.stage, status=item.status, outcome=item.outcome):
                result = view(item)
                self.assertEqual((result.state, result.stage, result.hint), (state, stage, hint))

    def test_campos_da_execucao_decisiva(self):
        result = view(
            execution("implement", "running", waiting=True, waiting_reason="fix_limit",
                      activity="run_fix", attempt=2)
        )
        self.assertEqual(result.waiting_reason, "fix_limit")
        self.assertEqual(result.activity, "run_fix")
        self.assertEqual(result.attempt, 2)
        self.assertEqual(result.since, at(9))
        self.assertEqual(view(execution("implement", outcome="pr_opened")).outcome, "pr_opened")

    def test_legado(self):
        result = view(execution("implement", "running", published=False))
        self.assertEqual(result.state, STATE_LEGACY)
        self.assertEqual(result.temporal_status, "running")
        self.assertEqual(result.hint, Hint(HINT_NONE))

    def test_rerun_vence_a_falha_anterior(self):
        result = view(
            execution("implement", "failed", started_at=at(10)),
            execution("implement", "running", started_at=at(11)),
        )
        self.assertEqual(result.state, STATE_RUNNING)
        self.assertEqual(result.since, at(11))
        self.assertEqual(result.steps[1].status, STEP_RUNNING)


class StepperTest(unittest.TestCase):
    def test_plan_feito_e_implement_rodando(self):
        result = view(
            execution("plan", outcome="planned", started_at=at(9), closed_at=at(10)),
            execution("implement", "running", started_at=at(10, 30), attempt=3),
        )
        plan, implement, review, done = result.steps
        self.assertEqual((plan.status, plan.duration), (STEP_DONE, timedelta(hours=1)))
        self.assertEqual(implement.status, STEP_RUNNING)
        self.assertEqual(implement.duration, timedelta(hours=1, minutes=30))
        self.assertEqual((implement.attempt, implement.attempt_limit), (3, 5))
        self.assertEqual(review.attempt_limit, 3)
        self.assertEqual(plan.attempt_limit, None)
        self.assertEqual((review.status, done.status), (STEP_NOT_STARTED, STEP_NOT_STARTED))

    def test_etapa_sem_execucao_com_posterior_conta_como_feita(self):
        result = view(execution("review", "running"))
        self.assertEqual([s.status for s in result.steps[:2]], [STEP_DONE, STEP_DONE])
        self.assertIsNone(result.steps[0].duration)

    def test_merged_fecha_o_done(self):
        result = view(execution("review", outcome="merged"))
        self.assertEqual(result.steps[3].status, STEP_DONE)

    def test_plan_blocked_nao_comecou(self):
        result = view(execution("plan", outcome="blocked"))
        self.assertEqual(result.steps[0].status, STEP_NOT_STARTED)

    def test_inicio_e_fim_por_step(self):
        v = view(
            execution("plan", started_at=at(8), closed_at=at(8, 30)),
            execution("implement", "running", started_at=at(10)),
        )
        plan, implement, review, done = v.steps
        self.assertEqual((plan.started_at, plan.finished_at), (at(8), at(8, 30)))
        self.assertEqual((implement.started_at, implement.finished_at), (at(10), None))
        self.assertEqual((review.started_at, review.finished_at), (None, None))
        self.assertEqual((done.started_at, done.finished_at), (None, None))

    def test_parada_tem_fim(self):
        v = view(execution("implement", "canceled", started_at=at(9), closed_at=at(9, 5)))
        self.assertEqual(v.steps[1].finished_at, at(9, 5))


class StageExecutionTest(unittest.TestCase):
    def fake(self, id: str, status, attributes: dict | None = None):
        pairs = [SearchAttributePair(key, value) for key, value in (attributes or {}).items()]
        return SimpleNamespace(
            id=id,
            status=status,
            start_time=at(9),
            close_time=at(10),
            typed_search_attributes=TypedSearchAttributes(pairs),
        )

    def test_com_search_attributes(self):
        item = self.fake(
            "implement-issue-u1",
            WorkflowExecutionStatus.FAILED,
            {issue_state.STAGE: "implement", issue_state.OUTCOME: "failed", issue_state.ATTEMPT: 2},
        )
        self.assertEqual(
            stage_execution(item),
            StageExecution(
                stage="implement", status="failed", started_at=at(9), closed_at=at(10),
                published=True, attempt=2, outcome="failed",
            ),
        )

    def test_sem_atributos_usa_o_prefixo_do_id(self):
        result = stage_execution(self.fake("review-issue-u1", None))
        self.assertEqual((result.stage, result.published, result.status), ("review", False, "running"))

    def test_id_que_nao_e_de_etapa(self):
        self.assertIsNone(stage_execution(self.fake("pause-issue-u1", WorkflowExecutionStatus.RUNNING)))




class RetryHintTest(unittest.TestCase):
    def test_retry_hint_por_etapa(self):
        cases = [
            ("plan", "Move the issue back to To Do to retry."),
            ("implement", "Move the issue back to In Progress to retry."),
            ("review", "Move the issue back to In Review to retry."),
        ]
        for stage, text in cases:
            with self.subTest(stage=stage):
                self.assertEqual(retry_hint(view(execution(stage, outcome="failed"))), text)
                self.assertEqual(RETRY_HINTS[stage], text)
        for stopped in (
            execution("implement", outcome="paused"),
            execution("plan", "canceled"),
            execution("review", "canceled", outcome="canceled"),
            execution("implement", outcome="stopped"),
            execution("review", "terminated"),
        ):
            with self.subTest(stopped=(stopped.status, stopped.outcome)):
                result = view(stopped)
                self.assertEqual(result.state, STATE_STOPPED)
                self.assertIsNone(retry_hint(result))
        self.assertIsNone(retry_hint(view(execution("review", outcome="merged"))))
        self.assertIsNone(retry_hint(view(execution("implement", "running"))))
        self.assertIsNone(retry_hint(None))

    def test_retry_hint_timed_out(self):
        self.assertEqual(retry_hint(view(execution("review", "timed_out"))),
                         "Move the issue back to In Review to retry.")

    def test_retry_hint_etapa_desconhecida(self):
        result = view(execution("plan", "failed", published=False))
        self.assertEqual(result.state, STATE_FAILED)
        self.assertEqual(result.hint, Hint(HINT_RETRY, None))
        self.assertFalse(result.published)
        self.assertEqual(retry_hint(result), "Check the run in Temporal before retrying.")
        self.assertEqual(RETRY_HINT_UNKNOWN, "Check the run in Temporal before retrying.")

    def test_legado_sem_falha_continua_legacy(self):
        for status in ("running", "completed", "canceled", "terminated"):
            with self.subTest(status=status):
                result = view(execution("implement", status, published=False))
                self.assertEqual(result.state, STATE_LEGACY)
                self.assertIsNone(retry_hint(result))

    def test_retry_hint_so_da_execucao_mais_recente(self):
        result = view(
            execution("review", outcome="failed", started_at=at(8)),
            execution("plan", "running", started_at=at(10)),
        )
        self.assertIsNone(retry_hint(result))


if __name__ == "__main__":
    unittest.main()
