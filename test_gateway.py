import os
import hmac
import time
import unittest
from pathlib import Path


@unittest.skipUnless(os.getenv("ECHO_GATEWAY_TEST"), "requires disposable Hermes home")
class Gateway(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def signed(delivery, test=False, offset=0):
        timestamp = str(int(time.time()) + offset)
        trigger = 'test-event' if test else 'single-click-hold'
        if test:
            field = b'name="test"\r\n\r\ntrue'
        else:
            field = (b'name="audio"; filename="clip.m4a"\r\nContent-Type: audio/mp4\r\n\r\n'
                     + Path(os.environ["ECHO_SAMPLE"]).read_bytes())
        data = b'--demo\r\nContent-Disposition: form-data; ' + field + b'\r\n--demo--\r\n'
        prefix = f'v1\n{timestamp}\n{delivery}\n{trigger}\n{int(test)}\n'.encode()
        key = os.environ['ECHO_SIGNING_SECRET'].strip().encode()
        headers = {'Content-Type': 'multipart/form-data; boundary=demo', 'X-Index-Webhook-Version': '1',
                   'X-Index-Delivery': delivery, 'X-Index-Trigger': trigger, 'X-Index-Timestamp': timestamp,
                   'X-Index-Signature': hmac.digest(key, prefix + data, 'sha256').hex()}
        if test:
            headers['X-Index-Test'] = 'true'
        return headers, data

    async def test_index(self):
        from hermes_cli.plugins import discover_plugins
        from gateway.config import PlatformConfig
        from gateway.platform_registry import platform_registry
        from aiohttp import ClientSession
        discover_plugins()
        entry = platform_registry.get("echo")
        self.assertIsNotNone(entry)
        cfg = PlatformConfig(enabled=True, extra={
            "port": 0, "python": os.environ["ECHO_PYTHON"], "model": os.environ["ECHO_MODEL"],
            "default_agent": "Atlas", "agents": {"Atlas": {}, os.environ["ECHO_EXPECT"]: {}}})
        adapter = entry.adapter_factory(cfg)
        self.assertTrue(await adapter.connect())
        self.addAsyncCleanup(adapter.disconnect)
        async with ClientSession() as client:
            url = f"http://127.0.0.1:{adapter.port}/index"
            self.assertEqual((await client.post(url)).status, 401)
            headers, body = self.signed("probe", True)
            for changes in ({"X-Index-Test": "false"}, {"X-Index-Delivery": "other"},
                            {"X-Index-Webhook-Version": "2"}, {"X-Index-Timestamp": "oops"},
                            {"X-Index-Signature": "0" * 64}):
                self.assertEqual((await client.post(url, headers=headers | changes, data=body)).status, 401)
            self.assertEqual((await client.post(url, headers=headers, data=body+b"!")).status, 401)
            stale, _ = self.signed("probe", True, -360)
            self.assertEqual((await client.post(url, headers=stale, data=body)).status, 401)
            self.assertEqual(await (await client.post(url, headers=headers, data=body)).json(), {"test": True})
            headers, form = self.signed("test-1")
            reply = await client.post(url, headers=headers, data=form)
            self.assertEqual(reply.status, 200)
            result = await reply.json()
            self.assertIn(os.environ["ECHO_EXPECT"], result["transcript"])
            self.assertEqual(result["targets"], {"Atlas": "new"})
            duplicate = await client.post(url, headers=headers, data=form)
            self.assertEqual(await duplicate.json(), {"duplicate": True})

    async def test_live_boundary(self):
        from aiohttp import web, ClientSession
        from aiohttp.test_utils import TestServer
        from hermes_cli.plugins import discover_plugins
        from gateway.config import PlatformConfig
        from gateway.platform_registry import platform_registry
        requests = []
        async def reject(request):
            requests.append(await request.json())
            raise web.HTTPForbidden()
        app = web.Application()
        app.router.add_post("/v1/runs", reject)
        async with TestServer(app) as server:
            discover_plugins()
            entry = platform_registry.get("echo")
            cfg = PlatformConfig(enabled=True, extra={
                "port": 0, "python": os.environ["ECHO_PYTHON"], "model": os.environ["ECHO_MODEL"],
                "dry_run": False, "default_agent": "Atlas", "agents": {"Atlas": {
                    "url": str(server.make_url("/")), "key_env": "ECHO_TEST_DESTINATION",
                    "thread": "main", "bot_chat_id": "test-chat"}}})
            adapter = entry.adapter_factory(cfg)
            self.assertTrue(await adapter.connect())
            self.addAsyncCleanup(adapter.disconnect)
            async with ClientSession() as client:
                headers, form = self.signed("test-2")
                reply = await client.post(f"http://127.0.0.1:{adapter.port}/index", headers=headers, data=form)
                self.assertEqual(reply.status, 502)
                self.assertEqual(requests[0]["session_id"], "test-chat")