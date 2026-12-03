import asyncio
import signal
import unittest
from datetime import timedelta
from pathlib import Path

from software_factory.orchestration.worker import (
    WORKER_GRACEFUL_SHUTDOWN,
    install_shutdown_handlers,
)

COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.yml"


class FakeLoop:
    def __init__(self) -> None:
        self.handlers: dict = {}

    def add_signal_handler(self, sig: int, callback) -> None:  # type: ignore[no-untyped-def]
        self.handlers[sig] = callback


class FakeWorker:
    def __init__(self) -> None:
        self.shutdowns = 0

    async def shutdown(self) -> None:
        self.shutdowns += 1


class ShutdownHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_sigterm_and_sigint_shut_down_the_worker_once(self) -> None:
        loop, worker = FakeLoop(), FakeWorker()
        install_shutdown_handlers(worker, loop)  # type: ignore[arg-type]
        self.assertEqual(set(loop.handlers), {signal.SIGTERM, signal.SIGINT})
        loop.handlers[signal.SIGTERM]()
        loop.handlers[signal.SIGINT]()
        await asyncio.sleep(0)
        self.assertEqual(worker.shutdowns, 1)


class ComposeTests(unittest.TestCase):
    def test_graceful_shutdown_fits_in_compose_grace_period(self) -> None:
        # Regex, não PyYAML: o PyYAML só chega como dependência transitiva.
        text = COMPOSE.read_text()
        worker = text.split("\n  worker:\n", 1)[1].split("\n  api:\n", 1)[0]
        self.assertRegex(worker, r"\n    stop_grace_period: 90s\n")
        self.assertLess(WORKER_GRACEFUL_SHUTDOWN, timedelta(seconds=90))


if __name__ == "__main__":
    unittest.main()
