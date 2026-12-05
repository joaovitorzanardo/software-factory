"""Leituras do visibility do Temporal para a UI (PER-29)."""

import asyncio
from typing import Any


async def ping(client: Any, timeout_s: float = 3.0) -> bool:
    """`True` se o Temporal responde a um `count_workflows` dentro do prazo; qualquer erro é `False`."""
    try:
        await asyncio.wait_for(client.count_workflows(), timeout_s)
    except Exception:
        return False
    return True
