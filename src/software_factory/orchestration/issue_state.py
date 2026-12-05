"""Estado da issue como search attributes do Temporal (PER-27).

As workflows de plan/implement/review publicam etapa, tentativa, activity, espera e
outcome com ``upsert_search_attributes``; a listagem filtra por eles no visibility.
Os atributos precisam estar registrados no namespace antes do primeiro upsert (o
worker registra na subida): upsert de atributo não registrado falha a workflow task
para sempre.
"""

import logging

from temporalio import workflow
from temporalio.api.enums.v1 import IndexedValueType
from temporalio.api.operatorservice.v1 import AddSearchAttributesRequest
from temporalio.client import Client
from temporalio.common import SearchAttributeKey
from temporalio.service import RPCError, RPCStatusCode

with workflow.unsafe.imports_passed_through():
    from software_factory.orchestration.models import (
        OUTCOME_BLOCKED,
        OUTCOME_DELIVERED,
        OUTCOME_PLANNED,
        OUTCOME_RESUMED,
        OUTCOME_SPLIT,
        OUTCOME_STOPPED,
        PlanResult,
    )

logger = logging.getLogger(__name__)

IDENTIFIER = SearchAttributeKey.for_keyword("FactoryIssueIdentifier")
STAGE = SearchAttributeKey.for_keyword("FactoryStage")
ATTEMPT = SearchAttributeKey.for_int("FactoryAttempt")
ACTIVITY = SearchAttributeKey.for_keyword("FactoryActivity")
WAITING = SearchAttributeKey.for_bool("FactoryWaiting")
WAITING_REASON = SearchAttributeKey.for_keyword("FactoryWaitingReason")
OUTCOME = SearchAttributeKey.for_keyword("FactoryOutcome")

SEARCH_ATTRIBUTES = (IDENTIFIER, STAGE, ATTEMPT, ACTIVITY, WAITING, WAITING_REASON, OUTCOME)

# Valor de FactoryActivity durante a espera de uma interrupção (_sleep_in_state).
ACTIVITY_INTERRUPTION_WAIT = "interruption_wait"


def publish_start(identifier: str, stage: str) -> None:
    workflow.upsert_search_attributes(
        [IDENTIFIER.value_set(identifier), STAGE.value_set(stage), WAITING.value_set(False)]
    )


def publish_activity(name: str) -> None:
    workflow.upsert_search_attributes([ACTIVITY.value_set(name)])


def publish_attempt(n: int) -> None:
    workflow.upsert_search_attributes([ATTEMPT.value_set(n)])


def publish_waiting(reason: str) -> None:
    workflow.upsert_search_attributes([WAITING.value_set(True), WAITING_REASON.value_set(reason)])


def publish_answered() -> None:
    workflow.upsert_search_attributes([WAITING.value_set(False), WAITING_REASON.value_unset()])


def publish_outcome(outcome: str) -> None:
    workflow.upsert_search_attributes(
        [OUTCOME.value_set(outcome), WAITING.value_set(False), WAITING_REASON.value_unset()]
    )


def plan_outcome(result: PlanResult) -> str:
    """Outcome da etapa de plan: blocked > stopped > split > delivered > resumed > planned."""
    if result.blocked:
        return OUTCOME_BLOCKED
    if result.stopped:
        return OUTCOME_STOPPED
    if result.split:
        return OUTCOME_SPLIT
    if result.delivered:
        return OUTCOME_DELIVERED
    if result.resumed:
        return OUTCOME_RESUMED
    return OUTCOME_PLANNED


async def register_search_attributes(client: Client) -> None:
    """Registra os atributos no namespace, um por chamada; os já existentes são ignorados.

    Uma chamada por atributo: num lote, um atributo existente faria o lote todo falhar.
    """
    for key in SEARCH_ATTRIBUTES:
        request = AddSearchAttributesRequest(
            namespace=client.namespace,
            search_attributes={key.name: IndexedValueType.ValueType(key.indexed_value_type.value)},
        )
        try:
            await client.operator_service.add_search_attributes(request)
        except RPCError as error:
            if error.status != RPCStatusCode.ALREADY_EXISTS:
                raise
    logger.info(
        "search attributes registrados: %s", ", ".join(key.name for key in SEARCH_ATTRIBUTES)
    )
