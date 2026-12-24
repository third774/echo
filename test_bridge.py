import asyncio
import os
import secrets
import unittest
from types import SimpleNamespace
from unittest.mock import patch


@unittest.skipUnless(os.getenv("ECHO_GATEWAY_TEST"), "requires disposable Hermes home")
class Relay(unittest.IsolatedAsyncioTestCase):
    async def test_gateway(self):
        from gateway.config import PlatformConfig
        from gateway.platform_registry import platform_registry
        from gateway.profile_routing import parse_profile_routes
        from gateway.run import GatewayRunner
        from hermes_cli.plugins import discover_plugins
        from test_gateway import Gateway
        from aiohttp import ClientSession
        import importlib

        discover_plugins()
        factory = platform_registry.get("echo").adapter_factory
        module = importlib.import_module(factory.__module__)
        secret = secrets.token_urlsafe(32)
        self.enterContext(patch.dict(os.environ, ECHO_BRIDGE_KEY=secret))
        channel = "test-" + secrets.token_hex(8)
        peer = dict(channel=channel, uid=os.getuid(), key_env="ECHO_BRIDGE_KEY")
        receiver = factory(PlatformConfig(enabled=True, extra={
            "receiver": peer, "default_name": "Atlas", "sender_id": "ring"}))
        cfg = SimpleNamespace(multiplex_profiles=True, _runtime_profile_homes=[("nova", None)],
            profile_routes=parse_profile_routes([dict(platform="echo", chat_id=x, profile=x.lower())
                                                for x in ("Nova", "Parked")]))
        runner = SimpleNamespace(config=cfg)
        runner._profile_name_for_source = GatewayRunner._profile_name_for_source.__get__(runner)
        receiver.gateway_runner = runner
        events = asyncio.Queue()
        async def capture(event):
            events.put_nowait(event)
            return "Received: " + event.text[:10]
        receiver.set_message_handler(capture)
        self.assertTrue(await receiver.connect(is_reconnect=False))
        self.addAsyncCleanup(receiver.disconnect)
        await receiver.disconnect()
        # A socket callback may run outside the credentials scope of connect().
        from agent.secret_scope import set_secret_scope, reset_secret_scope
        token = set_secret_scope({"ECHO_BRIDGE_KEY": secret})
        try:
            self.assertTrue(await receiver.connect(is_reconnect=True))
        finally:
            reset_secret_scope(token)
        bridge = importlib.import_module(module.__package__ + ".bridge")
        async def query(payload, **overrides):
            return await bridge.call(peer | overrides, payload)
        from agent.secret_scope import UnscopedSecretError
        with patch.object(bridge, "get_secret", side_effect=UnscopedSecretError("key", "no callback scope")):
            self.assertEqual(set(await receiver.receiver.dispatch({"op": "names"})), {"Atlas", "Nova"})
            reader, writer = await asyncio.open_unix_connection(bridge.address(peer))
            import hmac
            body = bridge.encode({"op": "names"})
            writer.write(hmac.digest(secret.encode(), body, "sha256") + body)
            try:
                self.assertIn(b'"Nova"', await asyncio.wait_for(reader.readline(), 2))
            finally:
                writer.close()
        self.assertEqual(set(await query({"op": "names"})), {"Atlas", "Nova"})
        with self.assertRaises(PermissionError):
            await query({"op": "names"}, uid=os.getuid()+1)
        with self.assertRaises(PermissionError):
            await query({"op": "names"}, key_env="ECHO_TEST_DESTINATION")
        with self.assertRaises(PermissionError):
            await query(dict(op="deliver", name="Unknown", text="hello", delivery="a"*64))
        for letter in "aab":
            result = await query(dict(op="deliver", name="Nova", text="hello", delivery=letter*64))
            self.assertEqual(result, letter*64)
        first, second = [await asyncio.wait_for(events.get(), 3) for _ in range(2)]
        self.assertEqual(first.source.profile, "nova")
        self.assertFalse(first.allow_gateway_control)
        self.assertNotEqual(receiver._event_session_key(first), receiver._event_session_key(second))
        self.assertTrue(events.empty())
        async with asyncio.timeout(3):
            while not (answer := await query(dict(op="result", delivery="a"*64))):
                await asyncio.sleep(.02)
        self.assertEqual(answer, ["Received: hello"])
        sender = factory(PlatformConfig(enabled=True, extra={
            "gateways": [peer], "dry_run": False, "default_agent": "Atlas", "port": 0,
            "python": os.environ["ECHO_PYTHON"], "model": os.environ["ECHO_MODEL"]}))
        await sender.connect()
        self.addAsyncCleanup(sender.disconnect)
        async with ClientSession() as client:
            h, data = Gateway.signed("local-test")
            reply = await client.post(f"http://127.0.0.1:{sender.port}/index", headers=h, data=data)
            self.assertEqual(reply.status, 200)
            self.assertIn("Atlas", (await reply.json())["runs"])
        event = await asyncio.wait_for(events.get(), 3)
        self.assertEqual(event.source.chat_id, "Atlas")
        self.assertTrue(event.text)
        pid = sender.worker.pid
        sender.settings["dry_run"] = True
        cfg._runtime_profile_homes.append(("orion", None))
        self.assertNotIn("Orion", await query({"op": "names"}))
        receiver.settings["auto_profiles"] = True
        cfg._runtime_profile_homes.append(("blocked", None))
        cfg.profile_routes += parse_profile_routes([dict(platform="echo", chat_id="Alias", profile="blocked", enabled=False)])
        self.assertEqual(set(await query({"op": "names"})), {"Atlas", "Nova", "Orion"})
        cfg._runtime_profile_homes.append(("atlas", None))
        with self.assertRaises(PermissionError):
            await query({"op": "names"})
        cfg._runtime_profile_homes.pop()
        cfg._runtime_profile_homes.pop()
        async with ClientSession() as client:
            async def record(delivery):
                h, data = Gateway.signed(delivery)
                return await client.post(f"http://127.0.0.1:{sender.port}/index", headers=h, data=data)
            self.assertEqual((await record("addition")).status, 200)
            self.assertEqual(sender.route("Orion, hello"), {"Orion": "new"})
            await query(dict(op="deliver", name="Orion", text="hello", delivery="c"*64))
            self.assertEqual((await asyncio.wait_for(events.get(), 3)).source.profile, "orion")
            cfg._runtime_profile_homes.pop()
            self.assertEqual((await record("removal")).status, 200)
            self.assertNotIn("Orion", sender.agents)
            self.assertEqual(sender.worker.pid, pid)
            with self.assertRaises(PermissionError):
                await query(dict(op="deliver", name="Orion", text="hello", delivery="d"*64))
            await receiver.disconnect()
            self.assertEqual((await record("unavailable")).status, 503)