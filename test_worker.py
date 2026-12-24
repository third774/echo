import asyncio
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, MagicMock

from aiohttp import web


# Use real pipes and a deterministic worker without loading Hermes or a model.
WORKER = """
import base64, json, sys, time
assert json.loads(input()) == ['Atlas']
print('ready', flush=True)
for line in sys.stdin:
    value = base64.b64decode(line).decode()
    if value == 'crash':
        sys.exit(1)
    if value == 'hang':
        time.sleep(10)
    print(json.dumps(value), flush=True)
"""


class Worker(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        spec = importlib.util.spec_from_file_location('echo_test', Path(__file__).with_name('__init__.py'))
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'echo_test': module, 'agent.secret_scope': MagicMock(),
                                      'gateway.config': MagicMock(),
                                      'gateway.platforms.base': MagicMock(BasePlatformAdapter=object)}):
            spec.loader.exec_module(module)
        spawn = asyncio.create_subprocess_exec

        async def start(python, isolated, script, model, **kwargs):
            return await spawn(python, isolated, '-c', WORKER, **kwargs)

        self.enterContext(patch.object(asyncio, 'create_subprocess_exec', start))
        self.enterContext(patch.object(module, 'DECODE_TIMEOUT', 0.2, create=True))
        adapter = self.adapter = module.Echo.__new__(module.Echo)
        adapter.settings = {'python': sys.executable, 'model': '', 'port': 0,
                            'agents': {'Atlas': {}}, 'default_agent': 'Atlas'}
        adapter.lock = asyncio.Lock()
        adapter.runner = adapter.worker = None
        adapter._mark_connected = adapter._mark_disconnected = lambda: None
        await adapter.connect()
        self.addAsyncCleanup(adapter.disconnect)

    async def check_recovery(self, fault):
        old = self.adapter.worker
        failed, second, third = await asyncio.wait_for(asyncio.gather(
            *(self.adapter.decode(value) for value in (fault, b'second', b'third')),
            return_exceptions=True), 2)
        self.assertIsInstance(failed, web.HTTPServiceUnavailable)
        self.assertIsNotNone(old.returncode)
        self.assertEqual((second, third), ('second', 'third'))

    async def test_cancelled_exchange_cannot_supply_next_reply(self):
        old = self.adapter.worker
        task = asyncio.create_task(self.adapter.decode(b'hang'))
        await asyncio.sleep(0)  # let the request reach the pipe
        self.assertTrue(self.adapter.lock.locked())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNotNone(old.returncode)
        self.assertEqual(await self.adapter.decode(b'next'), 'next')

    async def test_crash_recovery(self):
        await self.check_recovery(b'crash')

    async def test_timeout_recovery(self):
        await self.check_recovery(b'hang')
