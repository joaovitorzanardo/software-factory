import asyncio
import signal
import unittest
from datetime import timedelta
from pathlib import Path

import tempfile
from unittest import mock

import software_factory.orchestration.worker as worker_module
from software_factory.config import FactorySettings
from software_factory.orchestration.activities import SandboxActivities
from software_factory.orchestration.event_activities import EventActivities
from software_factory.orchestration.log_store import LogStore
from software_factory.providers.credentials import EnvCredentials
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


class ActivityRegistrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_availability_is_registered(self) -> None:
        self.assertIn("provider_availability", await self.registered_activities())

    async def test_split_activities_are_registered(self) -> None:
        names = await self.registered_activities()
        self.assertIn("create_sub_issue", names)
        self.assertIn("create_blocks_relation", names)

    async def test_sandbox_activities_get_log_store_on_token_db(self) -> None:
        (sandbox,) = {
            fn.__self__ for fn in await self.registered_functions()
            if isinstance(getattr(fn, "__self__", None), SandboxActivities)
        }  # fmt: skip
        self.assertIsInstance(sandbox.log_store, LogStore)
        self.assertEqual(sandbox.log_store._path, sandbox.settings.token_usage_db)

    async def test_worker_registers_record_event(self) -> None:
        functions = [fn for fn in await self.registered_functions() if fn.__name__ == "record_event"]
        self.assertEqual(len(functions), 1)
        events = functions[0].__self__
        self.assertIsInstance(events, EventActivities)
        self.assertTrue(events.store._path.endswith("t.db"))

    async def test_worker_registers_metadata_activities(self) -> None:
        names = await self.registered_activities()
        self.assertIn("record_issue", names)
        self.assertIn("record_pull", names)

    async def registered_activities(self) -> list[str]:
        return [getattr(fn, "__name__", "") for fn in await self.registered_functions()]

    async def registered_functions(self) -> list:

        captured: dict = {}

        class CapturingWorker:
            def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
                captured.update(kwargs)

            async def run(self) -> None:
                return None

        with tempfile.TemporaryDirectory() as tmp:
            settings = FactorySettings(
                e2b_api_key="e2b",
                credentials=EnvCredentials(anthropic_api_key="k"),
                github_app_id="1",
                github_app_private_key="-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----",
                linear_api_key="lin",
                token_usage_db=str(Path(tmp) / "t.db"),
            )
            with (
                mock.patch.object(worker_module.Client, "connect", mock.AsyncMock()),
                mock.patch.object(worker_module, "register_search_attributes", mock.AsyncMock()),
                mock.patch.object(worker_module, "Worker", CapturingWorker),
                mock.patch.object(worker_module, "install_shutdown_handlers"),
            ):
                await worker_module.run_worker(settings)
        return captured["activities"]


class ComposeTests(unittest.TestCase):
    def test_graceful_shutdown_fits_in_compose_grace_period(self) -> None:
        # Regex, não PyYAML: o PyYAML só chega como dependência transitiva.
        text = COMPOSE.read_text()
        worker = text.split("\n  worker:\n", 1)[1].split("\n  api:\n", 1)[0]
        self.assertRegex(worker, r"\n    stop_grace_period: 90s\n")
        self.assertLess(WORKER_GRACEFUL_SHUTDOWN, timedelta(seconds=90))


if __name__ == "__main__":
    unittest.main()
