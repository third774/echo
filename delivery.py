from urllib.parse import urlsplit
from aiohttp import ClientSession, ClientTimeout


async def submit(url, token, text, delivery_id, session=None):
    parsed = urlsplit(url)
    if not token or not parsed.hostname or parsed.username or parsed.query or parsed.fragment or not (
        parsed.scheme == "https" or parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1"}
    ):
        raise ValueError("Expected an authenticated HTTPS or loopback destination")
    headers = {"Authorization": "Bearer " + token, "Idempotency-Key": delivery_id}
    body = {"input": text}
    if session:
        body["session_id"] = session
    async with ClientSession(headers=headers, timeout=ClientTimeout(total=15)) as client:
        async with client.post(url.rstrip("/") + "/v1/runs", json=body, allow_redirects=False) as response:
            response.raise_for_status()
            if response.status not in (200, 202):
                raise ValueError("Unexpected run status")
            return (await response.json())["run_id"]
