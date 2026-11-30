import logging
from collections.abc import Iterable
from typing import Any

from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.linear.client import LinearClient
from software_factory.orchestration.dispatch import KIND_PLAN, start_issue_workflow
from software_factory.orchestration.models import (
    STATE_TODO,
    PendingIssue,
    PlanIssueInput,
    RepoHolders,
    RepoQueueRequest,
)
from software_factory.orchestration.repo_activities import ISSUE_REPO_QUERY
from software_factory.orchestration.reconcile_activities import ISSUE_NODE_FIELDS
from software_factory.orchestration.repo_queue import (
    HOLDING_STATES,
    issue_repo,
    issue_state,
    next_queued,
    repo_holders,
)

logger = logging.getLogger(__name__)

# Limite de complexidade do Linear: página pequena e conexões aninhadas limitadas.
QUEUE_PAGE_SIZE = 25
ATTACHMENTS_PAGE_SIZE = 20
EXTERNAL_LINKS_PAGE_SIZE = 10

_STATE_FILTERS = "\n      ".join(
    f'{{ state: {{ name: {{ eqIgnoreCase: "{name}" }} }} }}'
    for name in (STATE_TODO, *HOLDING_STATES)
)

# Campos de repo da issue na lista (conexões limitadas pela complexidade). A query de uma issue só
# (`issue_repo_of`) usa `ISSUE_REPO_QUERY`, os mesmos limites do `resolve_repo`.
REPO_FIELDS = f"""attachments(first: {ATTACHMENTS_PAGE_SIZE}) {{ nodes {{ url }} }}
      project {{ name externalLinks(first: {EXTERNAL_LINKS_PAGE_SIZE}) {{ nodes {{ url }} }} }}"""

# Só issues com label de gatilho (`$labelFilter`, `label_filter`), nos status da fila.
QUEUE_ISSUES_QUERY = f"""
query($after: String, $labelFilter: IssueLabelFilter!) {{
  issues(
    first: {QUEUE_PAGE_SIZE}
    after: $after
    filter: {{ and: [
      {{ or: [
      {_STATE_FILTERS}
      ] }}
      {{ labels: {{ some: $labelFilter }} }}
    ] }}
  ) {{
    nodes {{
      {ISSUE_NODE_FIELDS}
      {REPO_FIELDS}
    }}
    pageInfo {{ hasNextPage endCursor }}
  }}
}}
"""


def label_filter(trigger_labels: Iterable[str]) -> dict[str, Any]:
    """Filtro de label (sem diferenciar maiúsculas) para qualquer uma das labels de gatilho."""
    return {"or": [{"name": {"eqIgnoreCase": name}} for name in trigger_labels]}


class QueueActivities:
    def __init__(
        self,
        linear: LinearClient,
        temporal: Any,
        task_queue: str,
        trigger_labels: Iterable[str],
    ) -> None:
        self.linear = linear
        self.temporal = temporal
        self.task_queue = task_queue
        self.trigger_labels = tuple(trigger_labels)

    async def _all_nodes(self) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        after: str | None = None
        while True:
            data = await self.linear.execute(
                QUEUE_ISSUES_QUERY,
                {"after": after, "labelFilter": label_filter(self.trigger_labels)},
            )
            issues = data["issues"]
            nodes.extend(issues["nodes"])
            if not issues["pageInfo"]["hasNextPage"]:
                return nodes
            after = issues["pageInfo"]["endCursor"]

    @activity.defn
    async def list_repo_holders(self, request: RepoQueueRequest) -> RepoHolders:
        """Issues com label de gatilho em In Planning/In Progress/In Review que ocupam o repo,
        e o status atual de `exclude_issue_id` (a issue reivindicando)."""
        if request.repo is None:
            raise ApplicationError("list_repo_holders exige repo", non_retryable=True)
        nodes = await self._all_nodes()
        return RepoHolders(
            holders=tuple(
                repo_holders(nodes, request.repo, self.trigger_labels, request.exclude_issue_id)
            ),
            issue_state=issue_state(nodes, request.exclude_issue_id),
        )

    @activity.defn
    async def list_queue_heads(self, request: RepoQueueRequest) -> list[PendingIssue]:
        """Cabeça da fila de cada repo livre (ou só de `request.repo`)."""
        return next_queued(await self._all_nodes(), self.trigger_labels, request.repo)

    @activity.defn
    async def issue_repo_of(self, issue_id: str) -> str | None:
        """Repo da issue (pin > projeto), ou None se a issue não existe ou não resolve."""
        data = await self.linear.execute(ISSUE_REPO_QUERY, {"id": issue_id})
        found = data.get("issue")
        if found is None:
            return None
        return issue_repo(found)

    @activity.defn
    async def start_plan_workflow(self, issue: PlanIssueInput) -> bool:
        """Inicia o planejamento da issue; False se já há um rodando."""
        return await start_issue_workflow(
            self.temporal, self.task_queue, KIND_PLAN, issue, "fila do repo"
        )
