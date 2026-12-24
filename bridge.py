"""Authenticated, local-only handoff between Linux accounts. No agent API keys."""
import asyncio
import hmac
import json
import re
import socket
import struct
import time

from agent.secret_scope import get_secret


def address(peer):
    name = peer["channel"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
        raise ValueError("Invalid Echo channel")
    return "\0echo-v1-" + name


def check_uid(writer, peer):
    sock = writer.get_extra_info("socket")
    _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != peer["uid"]:
        raise PermissionError("Unexpected Echo peer UID")


def peer_key(peer):
    key = get_secret(peer["key_env"])
    if not key:
        raise PermissionError("Missing gateway secret")
    return key.encode()


def encode(data):
    return json.dumps(data).encode() + b"\n"


async def call(peer, request):
    async with asyncio.timeout(10):
        reader, writer = await asyncio.open_unix_connection(address(peer))
        try:
            check_uid(writer, peer)
            key = peer_key(peer)
            body = encode(request)
            if len(body) > 64000:
                raise ValueError("Recording too long")
            writer.write(hmac.digest(key, body, "sha256") + body)
            await writer.drain()
            response = json.loads(await reader.readline())
            if response is None:
                raise PermissionError("Gateway rejected Echo request")
            return response
        finally:
            writer.close()


async def discover(peers):
    groups = await asyncio.gather(*(call(peer, {"op": "names"}) for peer in peers))
    agents = {}
    seen = set()
    for peer, names in zip(peers, groups):
        for name in names:
            if not isinstance(name, str) or not name.strip() or name.casefold() in seen:
                raise ValueError("Duplicate Echo destination")
            seen.add(name.casefold())
            agents[name] = {"peer": peer}
    return agents


class Receiver:
    def __init__(self, adapter):
        self.adapter = adapter
        self.peer = adapter.settings["receiver"]
        # A socket callback has no guaranteed Hermes profile scope. Resolve
        # only this receiver's key at connect time, never in the callback.
        from agent.secret_scope import current_secret_scope, is_multiplex_active
        if is_multiplex_active() and current_secret_scope() is None:
            from gateway.run import _profile_runtime_scope
            from hermes_constants import get_routing_process_hermes_home
            if getattr(adapter, "_owner_profile", None) not in (None, "default"):
                raise PermissionError("Missing receiver profile scope")
            with _profile_runtime_scope(get_routing_process_hermes_home()):
                self.key = peer_key(self.peer)
        else:
            self.key = peer_key(self.peer)
        self.generated = []
        self.sender = adapter.settings["sender_id"]
        self.answers = {}
        self.done = {}
        self.pending = set()

    async def serve(self, reader, writer):
        try:
            async with asyncio.timeout(10):
                check_uid(writer, self.peer)
                mac = await reader.readexactly(32)
                body = await reader.readline()
                if not hmac.compare_digest(mac, hmac.digest(self.key, body, "sha256")):
                    raise PermissionError()
                request = json.loads(body)
                result = await self.dispatch(request)
                writer.write(encode(result))
                await writer.drain()
        except (OSError, ValueError, KeyError, TypeError, asyncio.IncompleteReadError):
            writer.write(encode(None))
        finally:
            writer.close()

    def remove_generated(self):
        if self.generated:
            cfg = self.adapter.gateway_runner.config
            owned = {id(route) for route in self.generated}
            cfg.profile_routes = [r for r in cfg.profile_routes if id(r) not in owned]
            self.generated = []

    def sync_routes(self, cfg):
        # Only synthesize routes on explicit receiver-wide opt-in. Never mutate
        # the YAML or override an existing (even disabled) operator route.
        from gateway.profile_routing import ProfileRoute
        from gateway.run import _multiplex_profile_homes
        owned = {id(r) for r in self.generated}
        fixed = [r for r in cfg.profile_routes or () if id(r) not in owned]
        explicit = [r for r in fixed if r.platform == "echo"]
        reserved = {(r.chat_id or "").casefold() for r in explicit}
        reserved.add(self.adapter.settings.get("default_name", "").casefold())
        generated = []
        for profile, _ in _multiplex_profile_homes(cfg):
            if profile == "default" or any(r.profile == profile for r in explicit):
                continue
            name = profile.replace("-", " ").replace("_", " ").title()
            if not name.strip() or name.casefold() in reserved:
                raise ValueError("Ambiguous Echo name; assign an explicit alias")
            reserved.add(name.casefold())
            generated.append(ProfileRoute(name="echo:" + profile, profile=profile,
                platform="echo", chat_id=name, user_id=self.sender))
        if generated != self.generated or not all(any(r is x for r in cfg.profile_routes) for x in self.generated):
            cfg.profile_routes = sorted(fixed + generated, key=lambda r: r.specificity, reverse=True)
            self.generated = generated

    def routes(self):
        adapter = self.adapter
        cfg = adapter.gateway_runner.config
        default = adapter.settings.get("default_name")
        targets = {default: "default"} if default else {}
        if cfg.multiplex_profiles and adapter.settings.get("auto_profiles") is True:
            self.sync_routes(cfg)
        else:
            self.remove_generated()
        if cfg.multiplex_profiles:
            for route in cfg.profile_routes or ():
                if (route.enabled and route.platform == "echo" and route.chat_id
                        and not route.thread_id and not route.guild_id
                        and route.user_id in (None, self.sender)
                        and route.bot_profile in (None, "default")):
                    if route.chat_id in targets:
                        raise ValueError("Ambiguous Echo route")
                    targets[route.chat_id] = route.profile
        return targets

    def source(self, name, target, delivery):
        source = self.adapter.build_source(name, user_id=self.sender, message_id=delivery, thread_id=delivery)
        if source.profile_route_rejected or (source.profile or "default") != target:
            raise PermissionError("Unavailable destination")
        return source

    async def dispatch(self, request):
        from gateway.platforms.base import MessageEvent
        routes = self.routes()
        if request["op"] == "names":
            names = []
            for name, profile in routes.items():
                try:
                    self.source(name, profile, "discovery")
                except PermissionError:
                    continue
                names.append(name)
            return names
        if request["op"] == "result":
            return self.answers[request["delivery"]][1]
        if request["op"] != "deliver":
            raise ValueError()
        name, text, delivery = request["name"], request["text"], request["delivery"]
        if not isinstance(text, str) or not text.strip() or not re.fullmatch("[0-9a-f]{64}", delivery):
            raise ValueError()
        source = self.source(name, routes[name], delivery)
        now = time.monotonic()
        self.done = {k:v for k,v in self.done.items() if v > now}
        if delivery in self.done:
            return delivery
        if delivery in self.pending:
            raise PermissionError()
        self.pending.add(delivery)
        try:
            event = MessageEvent(text=text, source=source, message_id=delivery, allow_gateway_control=False)
            self.answers[delivery] = (name, [])
            try:
                await self.adapter.handle_message(event)
            finally:
                if not getattr(event, "_gateway_accepted", False):
                    self.answers.pop(delivery, None)
            if not getattr(event, "_gateway_accepted", False):
                raise PermissionError("Gateway did not accept message")
            self.done[delivery] = time.monotonic() + 660
            asyncio.get_running_loop().call_later(660, self.answers.pop, delivery, None)
            return delivery
        finally:
            self.pending.discard(delivery)