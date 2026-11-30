"""Regras puras sobre dependências entre issues (relação `blocks` do Linear)."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from software_factory.orchestration.models import Blocker

COMPLETED_STATE_TYPE = "completed"
RELATIONS_PAGE_SIZE = 20


def _blocking_issues(relations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r["issue"] for r in relations if r.get("type") == "blocks" and r.get("issue")]


def unfinished_blockers(relations: list[dict[str, Any]]) -> list[Blocker]:
    """Issues que bloqueiam e não estão concluídas (cancelada ainda bloqueia), na ordem recebida.

    `relations` são os `nodes` de `inverseRelations` da issue bloqueada.
    """
    blockers = []
    for issue in _blocking_issues(relations):
        state = issue.get("state") or {}
        if str(state.get("type", "")).lower() == COMPLETED_STATE_TYPE:
            continue
        blockers.append(
            Blocker(
                identifier=issue["identifier"],
                title=issue.get("title", ""),
                state=state.get("name", ""),
                url=issue.get("url"),
            )
        )
    return blockers


def blocker_completion_times(relations: list[dict[str, Any]]) -> list[str]:
    """`completedAt` dos bloqueadores que têm essa data."""
    return [i["completedAt"] for i in _blocking_issues(relations) if i.get("completedAt")]


def blocked_comment_id(issue_id: str) -> str:
    """UUID v4 determinístico do comentário de dependências da issue (o Linear exige v4)."""
    digest = hashlib.sha256(f"blocked:{issue_id}".encode()).digest()[:16]
    return str(uuid.UUID(bytes=digest, version=4))


def render_blocked_comment(blockers: list[Blocker]) -> str:
    lines = [
        f"- [{b.identifier}]({b.url}) {b.title} — {b.state}"
        if b.url
        else f"- {b.identifier} {b.title} — {b.state}"
        for b in blockers
    ]
    return (
        "**software-factory está esperando dependências.**\n\n"
        "Esta issue só será planejada quando todas as issues que a bloqueiam estiverem concluídas:\n\n"
        + "\n".join(lines)
        + "\n\nO planejamento começa sozinho quando a última for concluída. "
        "Se uma delas não é mais dependência (ex.: foi cancelada), remova a relação "
        "e mova esta issue para outro status e de volta para To Do para disparar o planejamento de novo."
    )
