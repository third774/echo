import asyncio
import base64
import time
from .signing import verify, extract_audio
import hashlib
from .delivery import submit
from . import bridge
import json
from pathlib import Path

from aiohttp import web
from agent.secret_scope import get_secret
from gateway.config import Platform
from gateway.platforms.base import BasePlatformAdapter
from .routes import select

DECODE_TIMEOUT = 120


def register(ctx):
    ctx.register_platform(name="echo", label="Echo", adapter_factory=Echo, check_fn=lambda: True,
                          allowed_users_env="ECHO_ALLOWED_USERS")


class Echo(BasePlatformAdapter):
    def __init__(self, config):
        super().__init__(config, Platform("echo"))
        self.settings = config.extra
        self.runner = self.worker = None
        self.lock = asyncio.Lock()

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        cfg = self.settings
        if "receiver" in cfg:
            self.receiver = bridge.Receiver(self)
            self.listener = await asyncio.start_unix_server(self.receiver.serve, bridge.address(cfg["receiver"]))
            self._mark_connected()
            return True
        self.key = (get_secret("ECHO_SIGNING_SECRET") or "").strip().encode()
        self.seen = {}
        self.pending = set()
        if not self.key:
            raise ValueError("Set ECHO_SIGNING_SECRET")
        self.agents = await bridge.discover(cfg["gateways"]) if "gateways" in cfg else cfg["agents"]
        self.route("")
        try:
            await self._start_worker()
            app = web.Application(client_max_size=12 * 1024 * 1024)
            app.router.add_post("/index", self.receive)
            self.runner = web.AppRunner(app, access_log=None)
            await self.runner.setup()
            await web.TCPSite(self.runner, "127.0.0.1", cfg.get("port", 8976)).start()
            self.port = self.runner.addresses[0][1]
            self._mark_connected()
            return True
        except BaseException:
            await self.disconnect()
            raise

    async def disconnect(self):
        if getattr(self, "listener", None):
            self.listener.close()
            await self.listener.wait_closed()
            self.receiver.remove_generated()
        if self.runner:
            await self.runner.cleanup()
        async with self.lock:
            await self._stop_worker()
        self._mark_disconnected()

    async def _start_worker(self):
        cfg = self.settings
        self.worker = await asyncio.create_subprocess_exec(
            cfg["python"], "-I", str(Path(__file__).with_name("parakeet.py")), cfg["model"],
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            env={"PATH": "/usr/bin:/bin"})
        self.worker.stdin.write(json.dumps(list(self.agents)).encode() + b"\n")
        if await asyncio.wait_for(self.worker.stdout.readline(), 60) != b"ready\n":
            raise RuntimeError("Parakeet failed to load")

    async def _stop_worker(self):
        worker, self.worker = self.worker, None
        if worker is not None:
            if worker.returncode is None:
                try:
                    worker.kill()
                except ProcessLookupError:
                    pass
            await worker.wait()

    def route(self, text):
        return select(text, self.agents, self.settings["default_agent"], self.settings.get("default_thread", "new"))

    async def receive(self, request):
        delivery, test, body = await verify(request, self.key)
        now = time.monotonic()
        self.seen = {k: expiry for k, expiry in self.seen.items() if expiry > now}
        if delivery in self.seen:
            return web.json_response({"duplicate": True})
        if delivery in self.pending:
            raise web.HTTPServiceUnavailable()
        self.pending.add(delivery)
        try:
            if test:
                response = web.json_response({"test": True})
            else:
                response = await self.process_audio(await extract_audio(request, body), delivery)
            self.seen[delivery] = time.monotonic() + 660
            return response
        finally:
            self.pending.discard(delivery)

    async def process_audio(self, audio, delivery):
        text = await self.decode(audio)
        if not text:
            raise web.HTTPUnprocessableEntity()
        targets = self.route(text)
        if self.settings.get("dry_run") is not False:
            return web.json_response({"transcript": text, "targets": targets})
        if "gateways" in self.settings:
            if any(mode != "new" for mode in targets.values()):
                raise web.HTTPServiceUnavailable(reason="Gateway transport requires new threads")
            jobs = [bridge.call(self.agents[name]["peer"], dict(
                op="deliver", name=name, text=text,
                delivery=hashlib.sha256(json.dumps([delivery, name]).encode()).hexdigest()))
                for name in targets]
            results = await asyncio.gather(*jobs, return_exceptions=True)
            if any(isinstance(result, BaseException) for result in results):
                raise web.HTTPBadGateway()
            return web.json_response({"runs": dict(zip(targets, results))})
        jobs = []
        for name, mode in targets.items():
            dest = self.agents[name]
            session = dest.get("bot_chat_id") if mode == "main" else None
            key = get_secret(dest["key_env"])
            if not key or (mode == "main" and not session):
                raise web.HTTPServiceUnavailable()
            identity = hashlib.sha256(json.dumps([delivery, name]).encode()).hexdigest()
            jobs.append((dest["url"], key, text, identity, session))
        results = await asyncio.gather(*(submit(*job) for job in jobs), return_exceptions=True)
        if any(isinstance(result, BaseException) for result in results):
            raise web.HTTPBadGateway()
        return web.json_response({"runs": dict(zip(targets, results))})

    async def _refresh(self):
        if "gateways" not in self.settings:
            return
        try:
            roster = await bridge.discover(self.settings["gateways"])
            select("", roster, self.settings["default_agent"])
        except (OSError, TimeoutError, ValueError, RuntimeError) as exc:
            # Never turn an unavailable gateway into a partial routing table.
            raise web.HTTPServiceUnavailable(reason="Echo roster unavailable") from exc
        if roster.keys() != self.agents.keys():
            self.worker.stdin.write(json.dumps(list(roster)).encode() + b"\n")
            await self.worker.stdin.drain()
            if await self.worker.stdout.readline() != b"ready\n":
                raise ValueError("Worker rejected vocabulary update")
        self.agents = roster

    async def decode(self, audio):
        # Never release a partially consumed stream to the next request.
        async with self.lock:
            try:
                if self.worker is None or self.worker.returncode is not None:
                    await self._start_worker()
                async with asyncio.timeout(DECODE_TIMEOUT):
                    await self._refresh()
                    self.worker.stdin.write(base64.b64encode(audio) + b"\n")
                    await self.worker.stdin.drain()
                    line = await self.worker.stdout.readline()
                    if not line.endswith(b"\n"):
                        raise ValueError("Incomplete worker response")
                    text = json.loads(line)
                    if text is not None and not isinstance(text, str):
                        raise ValueError("Invalid worker response")
                    return text
            except asyncio.CancelledError:
                await self._stop_worker()
                raise
            except (OSError, TimeoutError, ValueError, RuntimeError) as exc:
                await self._stop_worker()
                raise web.HTTPServiceUnavailable() from exc

    def _final_delivery_metadata(self, source, metadata):
        return {**metadata, "thread_id": source.thread_id}

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        from gateway.platforms.base import SendResult
        receiver = getattr(self, "receiver", None)
        delivery = (metadata or {}).get("thread_id") or reply_to
        result = receiver.answers.get(delivery) if receiver else None
        if not result or result[0] != chat_id:
            return SendResult(success=False, error="Unknown Echo thread")
        result[1].append(content)
        return SendResult(success=True, message_id=f"{delivery}:{len(result[1])}")

    async def get_chat_info(self, chat_id):
        return {"name": "Index", "type": "dm"}