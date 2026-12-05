"""Servidor de teste do Temporal compartilhado pelos testes de uma classe.

Subir um ``WorkflowEnvironment`` time-skipping custa ~0,55 s; com um por
teste, os módulos de workflow passavam de um minuto. ``SharedTemporalTestCase``
sobe um servidor por classe no ``setUpClass`` (com ``asyncio.run``, fora do
event loop de cada teste) e entrega a cada teste um ``self.client`` próprio.

Esse client anota o id de todo workflow que o teste inicia, e um cleanup
termina os que ainda estiverem rodando. Sem isso, um workflow que fica vivo
sem worker (``start_workflow`` sem esperar o resultado, um teste que falha no
meio) prende o relógio do time-skipping, e o teste seguinte da classe que
depende de pular o tempo fica parado até o timeout.

Terminar o workflow não basta quando a activity segue em voo depois que ele
fecha (cancelamento com ``TRY_CANCEL``): a trava que ela segura vaza no
servidor. Esses testes usam ``isolated_client()``, um servidor só deles.

Worker e task queue continuam sendo criados por teste.

Os search attributes da PER-27 (``issue_state``) são registrados em cada
servidor; sem isso, o upsert numa workflow falha a workflow task para sempre.
"""

from __future__ import annotations

import asyncio
import unittest
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, ClassVar

from temporalio.client import (
    Client,
    Interceptor,
    OutboundInterceptor,
    StartWorkflowInput,
    WorkflowHandle,
)
from temporalio.service import RPCError
from temporalio.testing import WorkflowEnvironment

from software_factory.orchestration.issue_state import register_search_attributes


class _StartedWorkflows(Interceptor):
    """Anota o id de cada workflow iniciado com sucesso pelo client."""

    def __init__(self) -> None:
        self.ids: list[str] = []

    def intercept_client(self, next: OutboundInterceptor) -> OutboundInterceptor:
        return _StartedWorkflowsOutbound(next, self.ids)


class _StartedWorkflowsOutbound(OutboundInterceptor):
    def __init__(self, next: OutboundInterceptor, ids: list[str]) -> None:
        super().__init__(next)
        self._ids = ids

    async def start_workflow(self, input: StartWorkflowInput) -> WorkflowHandle[Any, Any]:
        handle = await super().start_workflow(input)
        self._ids.append(input.id)
        return handle


class SharedTemporalTestCase(unittest.IsolatedAsyncioTestCase):
    """Um servidor time-skipping por classe; client e cleanup por teste.

    Subclasses que sobrescreverem ``setUpClass`` ou ``asyncSetUp`` chamam
    ``super()``.
    """

    env: ClassVar[WorkflowEnvironment]
    client: Client

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        env = asyncio.run(WorkflowEnvironment.start_time_skipping())
        asyncio.run(register_search_attributes(env.client))
        cls.env = env
        cls.addClassCleanup(lambda: asyncio.run(env.shutdown()))

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        started = _StartedWorkflows()
        config = self.env.client.config()
        # Mantém os interceptors do ambiente: o de time-skipping está entre eles.
        config["interceptors"] = [*config["interceptors"], started]
        self.client = Client(**config)
        self.addAsyncCleanup(self._terminate_started, started)

    @asynccontextmanager
    async def isolated_client(self) -> AsyncIterator[Client]:
        """Client de um servidor time-skipping só deste bloco, fechado na saída.

        Para testes que cancelam um workflow com a activity ainda em voo
        (``TRY_CANCEL``): o workflow fecha antes da activity, o worker a
        cancela ao desligar e o servidor recusa o resultado, de modo que a
        trava de time-skipping que a activity segurava nunca é solta. No
        servidor compartilhado, isso pararia o relógio para o resto da classe.
        """
        async with await WorkflowEnvironment.start_time_skipping() as env:
            await register_search_attributes(env.client)
            yield env.client

    async def _terminate_started(self, started: _StartedWorkflows) -> None:
        for workflow_id in started.ids:
            try:
                await self.client.get_workflow_handle(workflow_id).terminate("fim do teste")
            except RPCError:
                # Workflow já encerrado.
                pass
