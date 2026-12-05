"""Apoio aos testes de cancelamento de workflow."""

import asyncio
from typing import Any

from temporalio import activity
from temporalio.client import Client, WorkflowFailureError

# Teto do loop de heartbeat: o teste nunca pendura se o cancelamento não chegar.
HEARTBEAT_LOOP_LIMIT = 300


async def heartbeat_until_cancelled(started: asyncio.Event) -> None:
    """Corpo de activity fake longa: marca o início e faz heartbeat em loop. Com `TRY_CANCEL` o
    workflow não espera por ela; o loop termina quando o worker desliga no fim do teste e a
    cancela."""
    started.set()
    for _ in range(HEARTBEAT_LOOP_LIMIT):
        activity.heartbeat()
        await asyncio.sleep(0.1)
    raise AssertionError("a activity não foi cancelada")


async def cancel_after(
    client: Client,
    run: Any,
    arg: Any,
    workflow_id: str,
    task_queue: str,
    started: asyncio.Event,
    stop_signal: str | None = None,
) -> WorkflowFailureError:
    """Inicia o workflow, espera `started`, cancela e devolve o erro do resultado. Com
    `stop_signal`, manda antes o signal `stop_requested`, como a pausa e o cancelamento."""
    handle = await client.start_workflow(run, arg, id=workflow_id, task_queue=task_queue)
    await asyncio.wait_for(started.wait(), timeout=30)
    if stop_signal is not None:
        await handle.signal("stop_requested", stop_signal)
    await handle.cancel()
    try:
        await handle.result()
    except WorkflowFailureError as error:
        return error
    raise AssertionError("o workflow terminou sem ser cancelado")
