import asyncio
import signal
import unittest

import uvicorn

from software_factory.__main__ import _Server, run_servers


class FakeServer:
    def __init__(self, fail: bool = False) -> None:
        self.should_exit = False
        self.fail = fail
        self.stopped = False

    async def serve(self) -> None:
        if self.fail:
            raise SystemExit(3)  # o uvicorn faz sys.exit(3) em falha de bind/lifespan
        while not self.should_exit:
            await asyncio.sleep(0.01)
        self.stopped = True


class CaptureSignalsTest(unittest.TestCase):
    def test_override_nao_mexe_nos_handlers(self) -> None:
        # `capture_signals` é API interna do uvicorn: se sumir, o override deixa de valer.
        self.assertTrue(hasattr(uvicorn.Server, "capture_signals"))
        antes = signal.getsignal(signal.SIGINT)
        with _Server(uvicorn.Config(lambda *a: None)).capture_signals():
            self.assertIs(signal.getsignal(signal.SIGINT), antes)
        self.assertIs(signal.getsignal(signal.SIGINT), antes)


class RunServersTest(unittest.IsolatedAsyncioTestCase):
    async def test_sinal_em_um_para_os_dois(self) -> None:
        a, b = FakeServer(), FakeServer()
        task = asyncio.create_task(run_servers([a, b]))
        await asyncio.sleep(0.05)
        b.should_exit = True
        await asyncio.wait_for(task, 1)
        self.assertTrue(a.stopped and b.stopped)

    async def test_falha_de_um_para_o_outro_e_propaga(self) -> None:
        a = FakeServer()
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(run_servers([a, FakeServer(fail=True)]), 1)
        self.assertTrue(a.stopped)
