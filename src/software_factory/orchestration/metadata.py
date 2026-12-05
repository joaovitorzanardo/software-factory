"""Metadados de projetos e issues vindos do Linear.

Define a query, os snapshots imutáveis e o parse da resposta. Sem efeitos além
da chamada ao `LinearClient`; a gravação fica no store.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from temporalio.exceptions import ApplicationError

from software_factory.linear.client import LinearClient

ISSUE_METADATA_QUERY = """
query IssueMetadata($id: String!) {
  issue(id: $id) {
    id identifier title url priority priorityLabel
    labels(first: 50) { nodes { name } }
    team { key }
    parent { id identifier title }
    project { id name description url }
  }
}
"""

_PULL_URL = re.compile(r"/pull/(\d+)(?:[/?#]|$)")


@dataclass(frozen=True)
class ProjectSnapshot:
    project_id: str
    name: str
    prefix: str | None
    description: str | None
    url: str | None


@dataclass(frozen=True)
class IssueSnapshot:
    issue_id: str
    identifier: str
    title: str
    url: str | None
    project: ProjectSnapshot | None
    epic_id: str | None
    epic_identifier: str | None
    epic_title: str | None
    type: str | None
    priority: int | None
    priority_label: str | None


def parse_issue_snapshot(issue: dict, trigger_labels: Iterable[str]) -> IssueSnapshot:
    """Monta o snapshot a partir do objeto `issue` da resposta do Linear.

    O prefixo do projeto é a chave do time; o tipo é a primeira label da issue
    cujo nome (em minúsculas) está nas labels de gatilho, com a grafia do Linear.
    """
    triggers = {label.lower() for label in trigger_labels}
    issue_type = next(
        (
            node["name"]
            for node in (issue.get("labels") or {}).get("nodes") or []
            if node["name"].lower() in triggers
        ),
        None,
    )
    raw_project = issue.get("project")
    project = None
    if raw_project:
        project = ProjectSnapshot(
            project_id=raw_project["id"],
            name=raw_project["name"],
            prefix=(issue.get("team") or {}).get("key"),
            description=raw_project.get("description"),
            url=raw_project.get("url"),
        )
    parent = issue.get("parent") or {}
    return IssueSnapshot(
        issue_id=issue["id"],
        identifier=issue["identifier"],
        title=issue["title"],
        url=issue.get("url"),
        project=project,
        epic_id=parent.get("id"),
        epic_identifier=parent.get("identifier"),
        epic_title=parent.get("title"),
        type=issue_type,
        priority=issue.get("priority"),
        priority_label=issue.get("priorityLabel"),
    )


async def fetch_issue_snapshot(
    linear: LinearClient, issue_id: str, trigger_labels: Iterable[str]
) -> IssueSnapshot | None:
    """Busca a issue no Linear; `None` se ela não existir.

    `issue(id:)` é não nulo: id apagado/desconhecido vem como erro GraphQL "Entity not found".
    """
    try:
        data = await linear.execute(ISSUE_METADATA_QUERY, {"id": issue_id})
    except ApplicationError as error:
        if "Entity not found" in str(error):
            return None
        raise
    issue = data.get("issue")
    if not issue:
        return None
    return parse_issue_snapshot(issue, trigger_labels)


def pull_number(url: str) -> int | None:
    """Número da PR em `.../pull/<n>`; `None` se a URL não casar."""
    match = _PULL_URL.search(url)
    return int(match.group(1)) if match else None
