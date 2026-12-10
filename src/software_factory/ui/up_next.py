"""O "Up next" do Project detail (PER-29, parte 2): issues do projeto no To Do, lidas do Linear na
hora, com cache curto em memória por processo.

Só `query`: nada é gravado no banco nem no Linear. Sucesso fica em cache por 60 s e falha por 15 s
(o Linear fora não recebe uma chamada por requisição); um `asyncio.Lock` por projeto faz
requisições simultâneas esperarem a mesma chamada.
"""

import asyncio
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from software_factory.config import Settings
from software_factory.linear.client import LinearClient
from software_factory.orchestration.dependencies import RELATIONS_PAGE_SIZE, unfinished_blockers
from software_factory.orchestration.models import STATE_TODO, Blocker
from software_factory.ui.assemble import iso
from software_factory.ui.reads import parse_iso

logger = logging.getLogger(__name__)

UP_NEXT_LIMIT = 5
UP_NEXT_PAGE_SIZE = 50
UP_NEXT_MAX_PAGES = 4

UP_NEXT_QUERY = f"""
query UpNext($projectId: ID!, $after: String) {{
  issues(first: {UP_NEXT_PAGE_SIZE}, after: $after, filter: {{
    project: {{ id: {{ eq: $projectId }} }},
    state: {{ name: {{ eqIgnoreCase: "{STATE_TODO}" }} }}
  }}) {{
    nodes {{
      id identifier title url priority priorityLabel createdAt
      labels(first: 50) {{ nodes {{ name }} }}
      history(first: 50) {{ nodes {{ createdAt toState {{ name }} }} }}
      inverseRelations(first: {RELATIONS_PAGE_SIZE}) {{
        nodes {{
          type
          issue {{ identifier title url completedAt state {{ name type }} }}
        }}
      }}
    }}
    pageInfo {{ hasNextPage endCursor }}
  }}
}}
"""


@dataclass(frozen=True)
class UpNextItem:
    identifier: str
    title: str
    url: str | None
    type: str
    priority: int
    priority_label: str | None
    todo_since: datetime
    blocked_by: tuple[Blocker, ...]


@dataclass(frozen=True)
class UpNextResult:
    available: bool
    reason: str | None  # "not_configured" | "unavailable" | None
    items: tuple[UpNextItem, ...]
    fetched_at: datetime | None
    total: int | None = None  # issues no To Do com label de gatilho (todas as páginas lidas)


NOT_CONFIGURED = UpNextResult(False, "not_configured", (), None)


def _nodes(container: dict | None) -> list[dict]:
    return (container or {}).get("nodes") or []


def _issue_type(node: dict, triggers: set[str]) -> str | None:
    return next(
        (
            label["name"]
            for label in _nodes(node.get("labels"))
            if label.get("name") and label["name"].lower() in triggers
        ),
        None,
    )


def _todo_since(node: dict) -> datetime | None:
    """A entrada mais recente em To Do no `history`; sem ela, `createdAt`."""
    entries = [
        parse_iso(item.get("createdAt"))
        for item in _nodes(node.get("history"))
        if str((item.get("toState") or {}).get("name", "")).lower() == STATE_TODO.lower()
    ]
    entries = [when for when in entries if when is not None]
    return max(entries) if entries else parse_iso(node.get("createdAt"))


def parse_up_next(
    nodes: list[dict], trigger_labels: Iterable[str], limit: int | None = UP_NEXT_LIMIT
) -> list[UpNextItem]:
    """Só issues com label de gatilho; prioridade 1→4 com 0 (sem prioridade) por último, depois a
    mais antiga no To Do. `limit=None` devolve todas."""
    triggers = {label.lower() for label in trigger_labels}
    items: list[UpNextItem] = []
    for node in nodes:
        issue_type = _issue_type(node, triggers)
        todo_since = _todo_since(node)
        if issue_type is None or todo_since is None or not node.get("identifier"):
            continue
        items.append(
            UpNextItem(
                identifier=node["identifier"],
                title=node.get("title") or "",
                url=node.get("url"),
                type=issue_type,
                priority=node.get("priority") or 0,
                priority_label=node.get("priorityLabel"),
                todo_since=todo_since,
                blocked_by=tuple(unfinished_blockers(_nodes(node.get("inverseRelations")))),
            )
        )
    items.sort(key=lambda item: (item.priority if 1 <= item.priority <= 4 else 5, item.todo_since))
    return items if limit is None else items[:limit]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class UpNext:
    """Client do Linear + labels de gatilho + cache por `project_id`."""

    def __init__(
        self,
        linear: LinearClient,
        trigger_labels: Iterable[str],
        clock: Callable[[], datetime] = _utc_now,
        ttl: timedelta = timedelta(seconds=60),
        error_ttl: timedelta = timedelta(seconds=15),
        timeout_s: float = 5.0,
    ) -> None:
        self._linear = linear
        self._trigger_labels = frozenset(trigger_labels)
        self._clock = clock
        self._ttl = ttl
        self._error_ttl = error_ttl
        self._timeout_s = timeout_s
        self._locks: dict[str, asyncio.Lock] = {}
        self._cache: dict[str, tuple[datetime, UpNextResult]] = {}

    @classmethod
    def from_settings(cls, settings: Settings) -> "UpNext | None":
        if not settings.linear_api_key:
            return None
        return cls(LinearClient(settings.linear_api_key), settings.trigger_labels)

    async def _fetch_nodes(self, project_id: str) -> list[dict]:
        """Lê as páginas do To Do até `hasNextPage` falso, `pageInfo` ausente ou o teto de
        `UP_NEXT_MAX_PAGES` (aí o total fica parcial e sai um warning)."""
        nodes: list[dict] = []
        after: str | None = None
        for page in range(1, UP_NEXT_MAX_PAGES + 1):
            data = await self._linear.execute(
                UP_NEXT_QUERY, {"projectId": project_id, "after": after}
            )
            issues = data["issues"]
            nodes.extend(_nodes(issues))
            info = issues.get("pageInfo") or {}
            after = info.get("endCursor")
            if not info.get("hasNextPage") or not after:
                return nodes
            if page == UP_NEXT_MAX_PAGES:
                logger.warning(
                    "Up next do projeto %s passou de %d páginas; total parcial",
                    project_id, UP_NEXT_MAX_PAGES,
                )  # fmt: skip
        return nodes

    async def get(self, project_id: str) -> UpNextResult:
        lock = self._locks.setdefault(project_id, asyncio.Lock())
        async with lock:
            cached = self._cache.get(project_id)
            if cached is not None and self._clock() < cached[0]:
                return cached[1]
            fetched_at = self._clock()
            try:
                async with asyncio.timeout(self._timeout_s):  # cobre todas as páginas
                    nodes = await self._fetch_nodes(project_id)
                ordered = parse_up_next(nodes, self._trigger_labels, limit=None)
                result = UpNextResult(
                    True, None, tuple(ordered[:UP_NEXT_LIMIT]), fetched_at, total=len(ordered)
                )
                ttl = self._ttl
            except Exception as error:  # Linear fora não derruba a rota.
                logger.warning(
                    "Up next indisponível para o projeto %s: %s",
                    project_id, type(error).__name__ if isinstance(error, TimeoutError) else error,
                )  # fmt: skip
                result = UpNextResult(False, "unavailable", (), fetched_at)
                ttl = self._error_ttl
            self._cache[project_id] = (self._clock() + ttl, result)
            return result


def up_next_json(result: UpNextResult, now: datetime) -> dict:
    """`in_todo_s` sai de `now` (a hora da resposta), não de quando o dado foi buscado."""
    return {
        "available": result.available,
        "reason": result.reason,
        "fetched_at": iso(result.fetched_at),
        "total": result.total,
        "items": [
            {
                "identifier": item.identifier,
                "title": item.title,
                "url": item.url,
                "type": item.type,
                "priority": {"value": item.priority, "label": item.priority_label},
                "todo_since": iso(item.todo_since),
                "in_todo_s": (now - item.todo_since).total_seconds(),
                "blocked_by": [
                    {
                        "identifier": blocker.identifier,
                        "title": blocker.title,
                        "state": blocker.state,
                        "url": blocker.url,
                    }
                    for blocker in item.blocked_by
                ],
            }
            for item in result.items
        ],
    }
