import asyncio
import contextlib
import logging
import signal
from collections.abc import Iterator, Sequence
from typing import Any

import uvicorn
from dotenv import load_dotenv
from temporalio.client import Client

from software_factory.api import create_app, create_private_app
from software_factory.config import Settings

logger = logging.getLogger(__name__)


class _Server(uvicorn.Server):
    """`uvicorn.Server` sem captura de sinais própria.

    Com dois servidores, o `capture_signals` do uvicorn encadeia handlers e reemite o sinal na saída
    de cada um, o que cancela o loop no meio do desligamento do outro. O `serve()` instala um handler
    único para os dois.
    """

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


async def run_servers(servers: Sequence[Any]) -> None:
    """Roda o `serve()` de cada servidor no mesmo loop e garante que parem juntos.

    O uvicorn marca `should_exit` no sinal, mas só o último servidor a instalar o handler o recebe.
    Por isso, quando um servidor sai (sinal, fim do `serve()` ou exceção), os outros são parados.
    """

    async def serve_one(server: Any) -> None:
        # Falha de bind ou de lifespan: o uvicorn chama `sys.exit(3)`, e um SystemExit dentro de Task
        # escapa do loop sem passar por wait/gather (cancelaria o outro servidor sem shutdown).
        # Vira exceção comum para a coordenação abaixo rodar.
        try:
            await server.serve()
        except SystemExit as exc:
            raise RuntimeError(f"servidor não subiu (código {exc.code})") from exc

    tasks = [asyncio.ensure_future(serve_one(server)) for server in servers]

    async def watch_exit_flag() -> None:
        # Poll: o uvicorn não expõe evento para `should_exit`, só o booleano.
        while not any(server.should_exit for server in servers):
            await asyncio.sleep(0.1)

    watcher = asyncio.ensure_future(watch_exit_flag())
    try:
        await asyncio.wait([*tasks, watcher], return_when=asyncio.FIRST_COMPLETED)
    finally:
        for server in servers:
            server.should_exit = True
        watcher.cancel()
        results = await asyncio.gather(*tasks, watcher, return_exceptions=True)
    for result in results[: len(tasks)]:
        if isinstance(result, BaseException):
            raise result


async def serve(settings: Settings) -> None:
    # Um único cliente do Temporal para os dois apps; os lifespans não reconectam.
    temporal = await Client.connect(settings.temporal_address)
    servers = [
        _Server(
            uvicorn.Config(
                create_app(settings, temporal_client=temporal),
                host=settings.host,
                port=settings.port,
            )
        )
    ]
    if settings.api_token:
        servers.append(
            _Server(
                uvicorn.Config(
                    create_private_app(settings, temporal_client=temporal),
                    host=settings.ui_host,
                    port=settings.ui_port,
                )
            )
        )
    else:
        logger.warning("FACTORY_API_TOKEN ausente: API privada desligada")
    loop = asyncio.get_running_loop()

    def stop() -> None:
        for server in servers:
            if server.should_exit:  # segundo sinal: sem esperar as conexões abertas
                server.force_exit = True
            server.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop)
    try:
        await run_servers(servers)
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(Settings.from_env()))


if __name__ == "__main__":
    main()
