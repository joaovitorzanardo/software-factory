import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta

import httpx

from software_factory.config import Settings
from software_factory.linear.client import LinearClient
from software_factory.orchestration.models import Blocker
from software_factory.ui.up_next import (
    NOT_CONFIGURED,
    UP_NEXT_MAX_PAGES,
    UP_NEXT_QUERY,
    UpNext,
    UpNextItem,
    UpNextResult,
    parse_up_next,
    up_next_json,
)

NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)


def node(
    identifier: str,
    *,
    priority: int = 0,
    labels: tuple[str, ...] = ("Feature",),
    created_at: str = "2026-12-01T09:00:00.000Z",
    history: list[dict] | None = None,
    relations: list[dict] | None = None,
) -> dict:
    return {
        "id": f"id-{identifier}",
        "identifier": identifier,
        "title": f"Título {identifier}",
        "url": f"https://linear.app/x/issue/{identifier}",
        "priority": priority,
        "priorityLabel": {0: "No priority", 1: "Urgent", 3: "Medium"}.get(priority, "High"),
        "createdAt": created_at,
        "labels": {"nodes": [{"name": name} for name in labels]},
        "history": {"nodes": history or []},
        "inverseRelations": {"nodes": relations or []},
    }


def entry(at: str, state: str) -> dict:
    return {"createdAt": at, "toState": {"name": state}}


def blocks(identifier: str, state_type: str) -> dict:
    return {
        "type": "blocks",
        "issue": {
            "identifier": identifier,
            "title": f"Bloqueio {identifier}",
            "url": f"https://linear.app/x/issue/{identifier}",
            "completedAt": None,
            "state": {"name": state_type.title(), "type": state_type},
        },
    }


class ParseTest(unittest.TestCase):
    def test_query(self) -> None:
        self.assertIn("$projectId: ID!", UP_NEXT_QUERY)
        self.assertIn('eqIgnoreCase: "To Do"', UP_NEXT_QUERY)
        self.assertIn("issues(first: 50", UP_NEXT_QUERY)
        self.assertIn("inverseRelations(first: 20)", UP_NEXT_QUERY)
        self.assertIn("$after: String", UP_NEXT_QUERY)
        self.assertIn("after: $after", UP_NEXT_QUERY)
        self.assertIn("pageInfo { hasNextPage endCursor }", UP_NEXT_QUERY)

    def test_parse_ordem(self) -> None:
        nodes = [
            node("A", priority=0),
            node("B", priority=3),
            node("C", priority=1, created_at="2026-12-03T09:00:00.000Z"),
            node("D", priority=1, created_at="2026-12-02T09:00:00.000Z"),
        ]
        items = parse_up_next(nodes, {"feature"})
        self.assertEqual([i.identifier for i in items], ["D", "C", "B", "A"])

    def test_parse_so_com_label_de_gatilho(self) -> None:
        nodes = [node("A", labels=("Docs",)), node("B", labels=("Docs", "Feature"))]
        items = parse_up_next(nodes, {"feature"})
        self.assertEqual([(i.identifier, i.type) for i in items], [("B", "Feature")])

    def test_parse_todo_since(self) -> None:
        history = [
            entry("2026-12-04T09:00:00.000Z", "To Do"),
            entry("2026-12-04T11:00:00.000Z", "To Do"),
            entry("2026-12-04T10:00:00.000Z", "In Progress"),
        ]
        items = parse_up_next([node("A", history=history), node("B")], {"feature"})
        by_id = {i.identifier: i for i in items}
        self.assertEqual(by_id["A"].todo_since, datetime(2026, 12, 4, 11, tzinfo=UTC))
        self.assertEqual(by_id["B"].todo_since, datetime(2026, 12, 1, 9, tzinfo=UTC))

    def test_parse_bloqueio(self) -> None:
        relations = [blocks("X-1", "started"), blocks("X-2", "completed")]
        item = parse_up_next([node("A", relations=relations)], {"feature"})[0]
        self.assertEqual(
            item.blocked_by,
            (Blocker("X-1", "Bloqueio X-1", "Started", "https://linear.app/x/issue/X-1"),),
        )

    def test_parse_campos(self) -> None:
        item = parse_up_next([node("A", priority=1)], {"feature"})[0]
        self.assertEqual(
            item,
            UpNextItem(
                "A", "Título A", "https://linear.app/x/issue/A", "Feature", 1, "Urgent",
                datetime(2026, 12, 1, 9, tzinfo=UTC), (),
            ),  # fmt: skip
        )

    def test_parse_limite(self) -> None:
        nodes = [node(f"N{i}") for i in range(7)]
        self.assertEqual(len(parse_up_next(nodes, {"feature"})), 5)
        self.assertEqual(len(parse_up_next(nodes, {"feature"}, limit=None)), 7)


class FakeLinear:
    """Sem `pages`, devolve `nodes` sem `pageInfo` (uma página). Com `pages`, devolve a página
    `n` com `pageInfo {hasNextPage, endCursor: "c<n>"}`; `endless` mantém `hasNextPage` true."""

    def __init__(self, nodes: list[dict] | None = None, status: int = 200, body=None, delay=0.0,
                 pages: list[list[dict]] | None = None, endless: bool = False):
        self.nodes = nodes or []
        self.status = status
        self.body = body
        self.delay = delay
        self.pages = pages
        self.endless = endless
        self.calls: list[dict] = []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(json.loads(request.content))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.body is not None:
            body = self.body
        elif self.pages is not None:
            index = len(self.calls) - 1
            page = self.pages[index] if index < len(self.pages) else []
            info = {"hasNextPage": self.endless or index + 1 < len(self.pages),
                    "endCursor": f"c{index + 1}"}
            body = {"data": {"issues": {"nodes": page, "pageInfo": info}}}
        else:
            body = {"data": {"issues": {"nodes": self.nodes}}}
        return httpx.Response(self.status, json=body)

    def client(self) -> LinearClient:
        return LinearClient("k", transport=httpx.MockTransport(self.handler))


class UpNextTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.now = NOW

    def build(self, fake: FakeLinear, **kwargs) -> UpNext:
        return UpNext(fake.client(), {"feature"}, clock=lambda: self.now, **kwargs)

    async def test_get_variaveis(self) -> None:
        fake = FakeLinear([node("A")])
        result = await self.build(fake).get("p1")
        self.assertEqual(fake.calls[0]["variables"], {"projectId": "p1", "after": None})
        self.assertEqual(fake.calls[0]["query"], UP_NEXT_QUERY)
        self.assertTrue(result.available)
        self.assertIsNone(result.reason)
        self.assertEqual([i.identifier for i in result.items], ["A"])
        self.assertEqual(result.fetched_at, NOW)

    async def test_total_e_corte(self) -> None:
        fake = FakeLinear([node(f"N{i}") for i in range(7)] + [node("D", labels=("Docs",))])
        result = await self.build(fake).get("p1")
        self.assertEqual(len(result.items), 5)
        self.assertEqual(result.total, 7)

    async def test_paginas(self) -> None:
        first = [node(f"A{i}", priority=3) for i in range(3)]
        second = [node(f"B{i}", priority=1) for i in range(4)]
        fake = FakeLinear(pages=[first, second])
        result = await self.build(fake).get("p1")
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(fake.calls[1]["variables"], {"projectId": "p1", "after": "c1"})
        self.assertEqual(result.total, 7)
        self.assertEqual([i.identifier for i in result.items], ["B0", "B1", "B2", "B3", "A0"])

    async def test_teto_de_paginas(self) -> None:
        fake = FakeLinear(pages=[[node("A")]], endless=True)
        with self.assertLogs("software_factory.ui.up_next", "WARNING"):
            result = await self.build(fake).get("p1")
        self.assertEqual(len(fake.calls), UP_NEXT_MAX_PAGES)
        self.assertTrue(result.available)
        self.assertEqual(result.total, 1)

    async def test_falha_sem_total(self) -> None:
        result = await self.build(FakeLinear(status=500, body={})).get("p1")
        self.assertIsNone(result.total)

    async def test_cache_60s(self) -> None:
        fake = FakeLinear([node("A")])
        up_next = self.build(fake)
        await up_next.get("p1")
        await up_next.get("p1")
        self.assertEqual(len(fake.calls), 1)
        self.now = NOW + timedelta(seconds=61)
        await up_next.get("p1")
        self.assertEqual(len(fake.calls), 2)
        await up_next.get("p2")
        self.assertEqual(len(fake.calls), 3)

    async def test_falha_cacheada(self) -> None:
        fake = FakeLinear(status=500, body={})
        up_next = self.build(fake)
        result = await up_next.get("p1")
        self.assertEqual((result.available, result.reason, result.items), (False, "unavailable", ()))
        self.now = NOW + timedelta(seconds=10)
        await up_next.get("p1")
        self.assertEqual(len(fake.calls), 1)
        self.now = NOW + timedelta(seconds=16)
        await up_next.get("p1")
        self.assertEqual(len(fake.calls), 2)

    async def test_429_e_erro_graphql(self) -> None:
        for fake in (FakeLinear(status=429, body={}), FakeLinear(body={"errors": [{"message": "x"}]})):
            with self.assertLogs("software_factory.ui.up_next", "WARNING") as logs:
                result = await self.build(fake).get("p1")
            self.assertEqual(result.reason, "unavailable")
            self.assertNotIn("Authorization", "".join(logs.output))

    async def test_corpo_sem_data(self) -> None:
        result = await self.build(FakeLinear(body={"x": 1})).get("p1")
        self.assertEqual(result.reason, "unavailable")

    async def test_timeout(self) -> None:
        fake = FakeLinear([node("A")], delay=0.2)
        result = await self.build(fake, timeout_s=0.05).get("p1")
        self.assertEqual(result.reason, "unavailable")

    async def test_requisicoes_simultaneas_uma_chamada(self) -> None:
        fake = FakeLinear([node("A")], delay=0.05)
        up_next = self.build(fake)
        first, second = await asyncio.gather(up_next.get("p1"), up_next.get("p1"))
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(first, second)

    def test_from_settings(self) -> None:
        self.assertIsNone(UpNext.from_settings(Settings(linear_webhook_secret="s")))
        built = UpNext.from_settings(Settings(linear_webhook_secret="s", linear_api_key="k"))
        self.assertIsInstance(built, UpNext)


class JsonTest(unittest.TestCase):
    def test_up_next_json(self) -> None:
        item = UpNextItem(
            "A", "Título", "u", "Feature", 1, "Urgent", NOW - timedelta(hours=1),
            (Blocker("X-1", "B", "Started", "bu"),),
        )  # fmt: skip
        result = UpNextResult(True, None, (item,), NOW, total=3)
        data = up_next_json(result, NOW)
        self.assertEqual(
            data,
            {
                "available": True,
                "reason": None,
                "fetched_at": "2026-12-05T12:00:00+00:00",
                "total": 3,
                "items": [
                    {
                        "identifier": "A",
                        "title": "Título",
                        "url": "u",
                        "type": "Feature",
                        "priority": {"value": 1, "label": "Urgent"},
                        "todo_since": "2026-12-05T11:00:00+00:00",
                        "in_todo_s": 3600.0,
                        "blocked_by": [
                            {"identifier": "X-1", "title": "B", "state": "Started", "url": "bu"}
                        ],
                    }
                ],
            },
        )
        later = up_next_json(result, NOW + timedelta(seconds=30))
        self.assertEqual(later["items"][0]["in_todo_s"], 3630.0)

    def test_not_configured(self) -> None:
        self.assertEqual(
            up_next_json(NOT_CONFIGURED, NOW),
            {
                "available": False, "reason": "not_configured", "fetched_at": None,
                "total": None, "items": [],
            },
        )


if __name__ == "__main__":
    unittest.main()
