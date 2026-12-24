import unittest
from aiohttp import web, ClientResponseError
from aiohttp.test_utils import TestServer
import delivery


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def test_thread_selection_on_wire(self):
        requests = []
        async def capture(request):
            requests.append((request.path, await request.json(), request.headers.get("Idempotency-Key")))
            raise web.HTTPForbidden()  # reject before any agent can run
        app = web.Application()
        app.router.add_post("/v1/runs", capture)
        async with TestServer(app) as server:
            url = str(server.make_url("/"))
            for session in (None, "canonical-id"):
                with self.assertRaises(ClientResponseError):
                    await delivery.submit(url, "test", "Hello", "recording", session)
        self.assertEqual(requests, [
            ("/v1/runs", {"input": "Hello"}, "recording"),
            ("/v1/runs", {"input": "Hello", "session_id": "canonical-id"}, "recording")])
