"""Escrita no Linear fora de activity, para as ações da UI (PER-53)."""

import hashlib
import logging
import uuid
from dataclasses import dataclass

from temporalio.exceptions import ApplicationError

from software_factory.linear.client import LinearClient
from software_factory.orchestration.linear_activities import (
    COMMENT_CREATE_MUTATION,
    COMMENT_EXISTS_QUERY,
    ISSUE_STATES_QUERY,
    UPDATE_STATE_MUTATION,
)

logger = logging.getLogger(__name__)

UI_FOOTER = "\n\n---\n_Enviado pela UI da software-factory._"


class LinearActionError(Exception):
    """Recusa de negócio (issue não encontrada, status inexistente); a mensagem vai ao cliente."""


def action_comment_id(*parts: str) -> str:
    """UUID v4 determinístico a partir de `parts`, no formato que o `commentCreate` aceita."""
    digest = hashlib.sha256("\x1f".join(parts).encode()).digest()[:16]
    return str(uuid.UUID(bytes=digest, version=4))


async def _comment_exists(client: LinearClient, issue_id: str, comment_id: str) -> bool:
    data = await client.execute(
        COMMENT_EXISTS_QUERY, {"issueId": issue_id, "commentId": comment_id}
    )
    issue = data.get("issue")
    if issue is None:
        raise LinearActionError(f"issue {issue_id} não encontrada no Linear")
    return bool(issue["comments"]["nodes"])


async def reply_comment(
    client: LinearClient, issue_id: str, parent_id: str, comment_id: str, body: str
) -> bool:
    """Responde ao comentário `parent_id`. True se criou, False se `comment_id` já existia."""
    if await _comment_exists(client, issue_id, comment_id):
        return False
    try:
        result = await client.execute(
            COMMENT_CREATE_MUTATION,
            {
                "input": {
                    "id": comment_id,
                    "issueId": issue_id,
                    "parentId": parent_id,
                    "body": body,
                }
            },
        )
        if not result["commentCreate"]["success"]:
            raise ApplicationError(f"Linear não criou o comentário na issue {issue_id}")
    except ApplicationError:
        # A mutation pode ter sido aplicada mesmo com a resposta perdida ou com erro.
        if await _comment_exists(client, issue_id, comment_id):
            return False
        raise
    logger.info("comentário %s criado na issue %s", comment_id, issue_id)
    return True


@dataclass(frozen=True)
class IssueStates:
    current: str
    states: tuple[dict, ...]


async def issue_states(client: LinearClient, issue_id: str) -> IssueStates:
    data = await client.execute(ISSUE_STATES_QUERY, {"id": issue_id})
    issue = data.get("issue")
    if issue is None:
        raise LinearActionError(f"issue {issue_id} não encontrada no Linear")
    return IssueStates(
        current=issue["state"]["name"], states=tuple(issue["team"]["states"]["nodes"])
    )


async def move_issue_to(
    client: LinearClient, issue_id: str, states: IssueStates, name: str
) -> bool:
    """True se moveu; False se a issue já está em `name`."""
    if states.current.lower() == name.lower():
        return False
    target = next((s for s in states.states if s["name"].lower() == name.lower()), None)
    if target is None:
        available = ", ".join(s["name"] for s in states.states)
        raise LinearActionError(
            f"status {name!r} não existe no time da issue (há: {available})"
        )
    result = await client.execute(UPDATE_STATE_MUTATION, {"id": issue_id, "stateId": target["id"]})
    if not result["issueUpdate"]["success"]:
        raise ApplicationError(f"Linear não atualizou o status da issue {issue_id}")
    logger.info("issue %s: %r → %r", issue_id, states.current, target["name"])
    return True
