"""Regras puras da fila por repo: uma issue da fábrica por repo, do planejamento ao Done."""

import hashlib
import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from software_factory.orchestration.dependencies import unfinished_blockers
from software_factory.orchestration.dispatch import KIND_PLAN
from software_factory.orchestration.models import (
    STATE_IN_PLANNING,
    STATE_IN_PROGRESS,
    STATE_IN_REVIEW,
    Blocker,
    PendingIssue,
)
from software_factory.orchestration.reconcile import pending_issue
from software_factory.orchestration.repos import pick_repo

HOLDING_STATES = (STATE_IN_PLANNING, STATE_IN_PROGRESS, STATE_IN_REVIEW)


def issue_repo(node: dict[str, Any]) -> str | None:
    """Repo da issue (pin > projeto), ou None se não der para resolver."""
    urls = [n["url"] for n in (node.get("attachments") or {}).get("nodes") or []]
    repo, _ = pick_repo(urls, node.get("project"))
    return repo


def _has_trigger_label(node: dict[str, Any], triggers: set[str]) -> bool:
    labels = (node.get("labels") or {}).get("nodes") or []
    return any(label.get("name", "").lower() in triggers for label in labels)


def repo_holders(
    nodes: list[dict[str, Any]],
    repo: str,
    trigger_labels: Iterable[str],
    exclude_issue_id: str,
) -> list[Blocker]:
    """Issues com label de gatilho em In Planning/In Progress/In Review que ocupam o repo."""
    triggers = {name.lower() for name in trigger_labels}
    holding = {state.lower() for state in HOLDING_STATES}
    holders = []
    for node in nodes:
        if node["id"] == exclude_issue_id:
            continue
        state = (node.get("state") or {}).get("name", "")
        if state.lower() not in holding or not _has_trigger_label(node, triggers):
            continue
        found = issue_repo(node)
        if found is None or found.lower() != repo.lower():
            continue
        holders.append(
            Blocker(
                identifier=node.get("identifier", ""),
                title=node.get("title", ""),
                state=state,
                url=node.get("url"),
            )
        )
    return holders


def issue_state(nodes: list[dict[str, Any]], issue_id: str) -> str | None:
    """Status da issue `issue_id` na lista, ou None se ela não está nela."""
    for node in nodes:
        if node["id"] == issue_id:
            return (node.get("state") or {}).get("name")
    return None


def next_queued(
    nodes: list[dict[str, Any]], trigger_labels: Iterable[str], repo: str | None
) -> list[PendingIssue]:
    """Cabeça da fila de cada repo livre (ou só de `repo`): a candidata mais antiga."""
    trigger_labels = list(trigger_labels)
    by_repo: dict[str, list[PendingIssue]] = {}
    for node in nodes:
        pending = pending_issue(node, trigger_labels)
        if pending is None or pending.kind != KIND_PLAN:
            continue
        if unfinished_blockers((node.get("inverseRelations") or {}).get("nodes") or []):
            continue
        found = issue_repo(node)
        if found is None or (repo is not None and found.lower() != repo.lower()):
            continue
        by_repo.setdefault(found.lower(), []).append(pending)
    heads = []
    for key, candidates in by_repo.items():
        if repo_holders(nodes, key, trigger_labels, exclude_issue_id=""):
            continue
        heads.append(
            min(
                candidates,
                key=lambda p: (datetime.fromisoformat(p.triggered_at), p.issue.identifier),
            )
        )
    return heads


def queued_comment_id(issue_id: str) -> str:
    """UUID v4 determinístico do comentário de fila da issue (o Linear exige v4)."""
    digest = hashlib.sha256(f"queued:{issue_id}".encode()).digest()[:16]
    return str(uuid.UUID(bytes=digest, version=4))


def render_queued_comment(repo: str, holders: list[Blocker], requeued: bool = False) -> str:
    lines = [
        f"- [{h.identifier}]({h.url}) {h.title} — {h.state}"
        if h.url
        else f"- {h.identifier} {h.title} — {h.state}"
        for h in holders
    ]
    return (
        f"**software-factory está na fila do repo {repo}.**\n\n"
        "A fábrica trabalha numa issue por repo, do planejamento ao Done. O repo está com:\n\n"
        + "\n".join(lines)
        + (
            "\n\nEsta issue estava num status que ocupa o repo e voltou para To Do para esperar a vez."
            if requeued
            else ""
        )
        + "\n\nO planejamento desta issue começa sozinho quando o repo liberar (a issue acima "
        "chegar em Done ou sair de In Planning, In Progress e In Review). Se ela travou "
        "(o workflow falhou), mova-a para fora desses status para liberar o repo."
    )
