from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from software_factory.orchestration.dependencies import COMPLETED_STATE_TYPE
from software_factory.orchestration.repo_queue import HOLDING_STATES
from software_factory.orchestration.models import (
    STATE_IN_PROGRESS,
    STATE_IN_REVIEW,
    STATE_TODO,
    HumanAnswer,
)

# Tipos de status do Linear em que a issue ainda não está pronta: só é planejada ao entrar em To Do.
NOT_READY_STATE_TYPES = ("backlog", "triage")


@dataclass(frozen=True)
class LinearIssue:
    id: str
    identifier: str
    title: str
    description: str | None
    url: str | None
    team_key: str | None
    labels: tuple[str, ...]


@dataclass(frozen=True)
class CommentReply:
    issue_id: str
    answer: HumanAnswer


def _trigger_label_ids(data: dict[str, Any], trigger_labels: Iterable[str]) -> set[str]:
    triggers = {name.lower() for name in trigger_labels}
    return {
        label["id"]
        for label in data.get("labels") or []
        if label.get("name", "").lower() in triggers
    }


def should_process(payload: dict[str, Any], trigger_labels: Iterable[str]) -> bool:
    """Issue com label de gatilho que entrou em To Do, ou criada/recebeu a label fora de
    Backlog/Triage."""
    if payload.get("type") != "Issue":
        return False
    data = payload.get("data") or {}
    trigger_ids = _trigger_label_ids(data, trigger_labels)
    if not trigger_ids:
        return False
    if _entered_state(payload, trigger_labels, STATE_TODO):
        return True
    state_type = str((data.get("state") or {}).get("type", "")).lower()
    if state_type in NOT_READY_STATE_TYPES:
        return False

    action = payload.get("action")
    if action == "create":
        return True
    if action == "update":
        updated_from = payload.get("updatedFrom") or {}
        if "labelIds" not in updated_from:
            return False
        previous = set(updated_from["labelIds"] or [])
        return bool(trigger_ids - previous)
    return False


def _entered_state(payload: dict[str, Any], trigger_labels: Iterable[str], state: str) -> bool:
    """Issue com label de gatilho cujo status acabou de mudar para `state`."""
    if payload.get("type") != "Issue" or payload.get("action") != "update":
        return False
    if "stateId" not in (payload.get("updatedFrom") or {}):
        return False
    data = payload.get("data") or {}
    current = data.get("state") or {}
    if str(current.get("name", "")).lower() != state.lower():
        return False
    return bool(_trigger_label_ids(data, trigger_labels))


def should_implement(payload: dict[str, Any], trigger_labels: Iterable[str]) -> bool:
    """Issue com label de gatilho cujo status acabou de mudar para In Progress."""
    return _entered_state(payload, trigger_labels, STATE_IN_PROGRESS)


def should_review(payload: dict[str, Any], trigger_labels: Iterable[str]) -> bool:
    """Issue com label de gatilho cujo status acabou de mudar para In Review."""
    return _entered_state(payload, trigger_labels, STATE_IN_REVIEW)


def should_unblock(payload: dict[str, Any]) -> bool:
    """Issue (qualquer uma, com ou sem label) cujo status acabou de mudar para um tipo
    `completed`; `canceled` não libera os dependentes."""
    if payload.get("type") != "Issue" or payload.get("action") != "update":
        return False
    if "stateId" not in (payload.get("updatedFrom") or {}):
        return False
    state = (payload.get("data") or {}).get("state") or {}
    return str(state.get("type", "")).lower() == COMPLETED_STATE_TYPE


def should_release(payload: dict[str, Any], trigger_labels: Iterable[str]) -> bool:
    """Issue com label de gatilho cujo status acabou de mudar para um que não ocupa o repo
    (Done, Canceled, Backlog...): a vez do repo pode passar para a próxima da fila."""
    if payload.get("type") != "Issue" or payload.get("action") != "update":
        return False
    if "stateId" not in (payload.get("updatedFrom") or {}):
        return False
    data = payload.get("data") or {}
    name = str((data.get("state") or {}).get("name", "")).lower()
    if name in {state.lower() for state in HOLDING_STATES}:
        return False
    return bool(_trigger_label_ids(data, trigger_labels))


def should_release_on_label_or_remove(
    payload: dict[str, Any], trigger_labels: Iterable[str]
) -> bool:
    """Issue que deixou de ocupar o repo sem mudar de status: perdeu a label de gatilho num status
    que ocupa o repo (In Planning/In Progress/In Review) ou foi removida.

    O payload só traz os ids das labels antigas (`updatedFrom.labelIds`), não os nomes: vale
    "perdeu alguma label e não tem mais label de gatilho". Remoção sem dados de label também vale
    (o avanço é inofensivo se o repo seguir ocupado)."""
    if payload.get("type") != "Issue":
        return False
    data = payload.get("data") or {}
    if not data.get("id"):
        return False
    action = payload.get("action")
    if action == "remove":
        if data.get("labels") is None:
            return True
        return bool(_trigger_label_ids(data, trigger_labels))
    if action != "update":
        return False
    updated_from = payload.get("updatedFrom") or {}
    if "labelIds" not in updated_from:
        return False
    if _trigger_label_ids(data, trigger_labels):
        return False
    previous = set(updated_from["labelIds"] or [])
    current = set(data.get("labelIds") or [label["id"] for label in data.get("labels") or []])
    if not previous - current:
        return False
    name = str((data.get("state") or {}).get("name", "")).lower()
    return name in {state.lower() for state in HOLDING_STATES}


def parse_issue(payload: dict[str, Any]) -> LinearIssue:
    data = payload["data"]
    team = data.get("team") or {}
    return LinearIssue(
        id=data["id"],
        identifier=data.get("identifier", ""),
        title=data.get("title", ""),
        description=data.get("description"),
        url=payload.get("url") or data.get("url"),
        team_key=team.get("key"),
        labels=tuple(label["name"] for label in data.get("labels") or []),
    )


def parse_reply(payload: dict[str, Any]) -> CommentReply | None:
    """Comentário criado como reply (tem parentId) numa issue; senão None."""
    if payload.get("type") != "Comment" or payload.get("action") != "create":
        return None
    data = payload.get("data") or {}
    parent_id, issue_id, body = data.get("parentId"), data.get("issueId"), data.get("body")
    if not parent_id or not issue_id or not body:
        return None
    return CommentReply(
        issue_id=issue_id,
        answer=HumanAnswer(
            question_id=parent_id, comment_id=str(data.get("id", "")), body=body
        ),
    )
