"""Payloads de exemplo no formato dos webhooks de Issue do Linear."""

from typing import Any

FEATURE = {"id": "label-feature", "name": "Feature", "color": "#BB87FC"}
BUG = {"id": "label-bug", "name": "bug", "color": "#EB5757"}
DOCS = {"id": "label-docs", "name": "Docs", "color": "#4EA7FC"}

BACKLOG = {"id": "s-backlog", "name": "Backlog", "type": "backlog"}
TRIAGE = {"id": "s-triage", "name": "Triage", "type": "triage"}
TODO = {"id": "s-todo", "name": "To Do", "type": "unstarted"}
DONE = {"id": "s-done", "name": "Done", "type": "completed"}
CANCELED = {"id": "s-canceled", "name": "Canceled", "type": "canceled"}
PAUSED = {"id": "s-paused", "name": "Paused", "type": "started"}


def issue_payload(
    action: str = "create",
    labels: list[dict[str, str]] | None = None,
    updated_from: dict[str, Any] | None = None,
    webhook_timestamp: int = 0,
    type_: str = "Issue",
    state: dict[str, str] | None = None,
) -> dict[str, Any]:
    labels = labels or []
    payload: dict[str, Any] = {
        "action": action,
        "type": type_,
        "url": "https://linear.app/acme/issue/ENG-12/titulo",
        "webhookTimestamp": webhook_timestamp,
        "data": {
            "id": "issue-uuid",
            "identifier": "ENG-12",
            "title": "Título",
            "description": "Descrição",
            "team": {"id": "team-uuid", "key": "ENG", "name": "Engineering"},
            "labelIds": [label["id"] for label in labels],
            "labels": labels,
        },
    }
    if state is not None:
        payload["data"]["state"] = state
    if updated_from is not None:
        payload["updatedFrom"] = updated_from
    return payload


def comment_payload(
    parent_id: str | None = "question-1",
    body: str = "Use bcrypt",
    action: str = "create",
    webhook_timestamp: int = 0,
) -> dict[str, Any]:
    return {
        "action": action,
        "type": "Comment",
        "webhookTimestamp": webhook_timestamp,
        "data": {
            "id": "comment-1",
            "body": body,
            "issueId": "issue-uuid",
            "parentId": parent_id,
            "userId": "user-1",
        },
    }
