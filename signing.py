"""Pebble Index 01 v1: authenticate the original bytes before multipart parsing."""
import hashlib
import hmac
import re
import time

from aiohttp import BodyPartReader, MultipartReader, StreamReader, web


async def verify(request, key):
    def field(name, default=""):
        values = request.headers.getall("X-Index-" + name, [])
        if len(values) > 1:
            raise web.HTTPUnauthorized()
        return values[0] if values else default

    version = field("Webhook-Version")
    stamp = field("Timestamp")
    delivery = field("Delivery")
    trigger = field("Trigger")
    test = field("Test", "false")
    signature = field("Signature")
    if (version != "1" or not re.fullmatch(r"[0-9]{1,12}", stamp)
            or not delivery or len(delivery) > 256 or not delivery.isascii()
            or not re.fullmatch(r"[0-9a-f]{64}", signature)
            or test not in ("true", "false")
            or trigger not in ("single-click-hold", "double-click-hold", "test-event")
            or (test == "true") != (trigger == "test-event")
            or "Content-Encoding" in request.headers):
        raise web.HTTPUnauthorized()
    body = await request.read()
    prefix = f"v{version}\n{stamp}\n{delivery}\n{trigger}\n{int(test == 'true')}\n"
    mac = hmac.new(key, prefix.encode(), hashlib.sha256)
    mac.update(body)
    if not hmac.compare_digest(mac.hexdigest(), signature) or abs(int(time.time()) - int(stamp)) > 300:
        raise web.HTTPUnauthorized()
    return delivery, test == "true", body


async def extract_audio(request, body):
    if request.content_type != "multipart/form-data":
        raise web.HTTPBadRequest()
    # request.read() drained the socket. Parse the authenticated copy only.
    stream = StreamReader(request.protocol, limit=len(body) + 1)
    stream.feed_data(body)
    stream.feed_eof()
    try:
        async for part in MultipartReader(request.headers, stream):
            if not isinstance(part, BodyPartReader):
                raise web.HTTPBadRequest()
            if part.name == "audio":
                return await part.read(decode=False)
    except (ValueError, AssertionError, KeyError) as exc:
        raise web.HTTPBadRequest() from exc
    raise web.HTTPBadRequest()
