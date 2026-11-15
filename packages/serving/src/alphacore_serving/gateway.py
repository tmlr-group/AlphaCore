"""Authenticated OpenAI-compatible transport; engine-internal scheduling stays upstream."""

import asyncio
import json
import math
import secrets
from dataclasses import dataclass

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from .pool import AdmissionError, ModelIdentity, Pool


@dataclass(frozen=True)
class GatewayLimits:
    request_seconds: float = 120
    max_body_bytes: int = 1024 * 1024
    connect_retries: int = 1

    def __post_init__(self):
        if not math.isfinite(self.request_seconds) or self.request_seconds <= 0:
            raise ValueError("request deadline must be positive and finite")
        if self.max_body_bytes < 1 or self.connect_retries < 0:
            raise ValueError("body and retry limits must be nonnegative")


def create_app(
    pool: Pool,
    models: dict[str, ModelIdentity],
    credentials: dict[str, str],
    client: httpx.AsyncClient,
    *,
    limits: GatewayLimits = GatewayLimits(),
):
    """The caller owns and closes the HTTP client and controller.

    Credentials map opaque bearer keys to deployment-owned tenant IDs. Only
    configured logical model IDs are accepted; requests never supply replica URLs.
    Use one ASGI worker for this in-memory controller. TLS belongs at deployment.
    """
    if not models or not credentials or not all(credentials):
        raise ValueError("models and nonempty bearer credentials are required")
    if set(credentials.values()) - pool.tenants.keys():
        raise ValueError("credentials reference an unknown tenant")
    models = dict(models)
    credentials = dict(credentials)

    def authenticate(request):
        supplied = request.headers.get("authorization", "")
        for key, tenant in credentials.items():
            if secrets.compare_digest(supplied.encode(), f"Bearer {key}".encode()):
                return tenant
        return None

    async def list_models(request):
        if authenticate(request) is None:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse(
            {
                "object": "list",
                "data": [
                    {"id": name, "object": "model", "owned_by": "deployment"} for name in models
                ],
            }
        )

    async def generate(request: Request):
        if request.path_params["operation"] not in {"chat/completions", "completions"}:
            return JSONResponse({"error": "unknown operation"}, status_code=404)
        tenant = authenticate(request)
        if tenant is None:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + limits.request_seconds
        body = bytearray()
        try:

            async def read_body():
                async for chunk in request.stream():
                    if len(body) + len(chunk) > limits.max_body_bytes:
                        raise ValueError("request body too large")
                    body.extend(chunk)

            await asyncio.wait_for(read_body(), deadline - loop.time())
            payload = json.loads(body)
            if not isinstance(payload, dict) or payload.get("model") not in models:
                raise ValueError("unknown logical model")
            if "stream" in payload and not isinstance(payload["stream"], bool):
                raise ValueError("stream must be a boolean")
        except (ValueError, TypeError, asyncio.TimeoutError):
            return JSONResponse({"error": "invalid or expired request"}, status_code=400)
        logical_model = payload["model"]
        identity = models[logical_model]
        payload["model"] = identity.name
        excluded = set()
        replica = None
        upstream = None
        transferred = False
        owner = asyncio.current_task()

        async def watch_disconnect():
            while True:
                message = await request.receive()
                if message["type"] == "http.disconnect":
                    owner.cancel()
                    return

        disconnect = asyncio.create_task(watch_disconnect())
        try:
            for attempt in range(limits.connect_retries + 1):
                replica = await pool.acquire(tenant, identity, deadline, frozenset(excluded))
                upstream_request = client.build_request(
                    "POST",
                    f"{replica.url.rstrip('/')}/{request.path_params['operation']}",
                    json=payload,
                )
                try:
                    # Retry only a connection that never dispatched the request.
                    upstream = await asyncio.wait_for(
                        client.send(upstream_request, stream=True), deadline - loop.time()
                    )
                    break
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    excluded.add(replica.name)
                    pool.release(tenant, replica)
                    replica = None
                    if attempt == limits.connect_retries:
                        raise
            if upstream.status_code != 200:
                status = upstream.status_code
                return JSONResponse({"error": "upstream rejected request"}, status_code=status)
            if not payload.get("stream", False):
                raw = await asyncio.wait_for(upstream.aread(), deadline - loop.time())
                result = json.loads(raw)
                if not isinstance(result, dict) or result.get("model") != identity.name:
                    raise ValueError("upstream response model mismatch")
                # Expose the stable logical model selected by the client.
                result["model"] = logical_model
                return JSONResponse(result)

            async def stream():
                iterator = upstream.aiter_lines().__aiter__()
                while True:
                    try:
                        line = await asyncio.wait_for(iterator.__anext__(), deadline - loop.time())
                    except StopAsyncIteration:
                        break
                    if line.startswith("data:") and line[5:].strip() != "[DONE]":
                        event = json.loads(line[5:])
                        if "model" in event:
                            if event["model"] != identity.name:
                                raise ValueError("upstream stream model mismatch")
                            event["model"] = logical_model
                        line = "data: " + json.dumps(event)
                    yield (line + "\n").encode()

            class LeasedStream(StreamingResponse):
                async def __call__(self, scope, receive, send):
                    async def send_with_deadline(message):
                        await asyncio.wait_for(send(message), deadline - loop.time())

                    try:
                        # A client that stops reading can block ASGI writes even
                        # when waiting for the next upstream frame is bounded.
                        await super().__call__(scope, receive, send_with_deadline)
                    finally:
                        try:
                            await upstream.aclose()
                        finally:
                            pool.release(tenant, replica)

            response = LeasedStream(stream(), media_type="text/event-stream")
            response.headers["x-alphacore-model-revision"] = identity.revision
            response.headers["x-alphacore-replica"] = replica.name
            disconnect.cancel()
            await asyncio.gather(disconnect, return_exceptions=True)
            transferred = True
            return response
        except (AdmissionError, asyncio.TimeoutError):
            return JSONResponse(
                {"error": "admission or request deadline exceeded"}, status_code=503
            )
        except (httpx.HTTPError, ValueError):
            return JSONResponse({"error": "upstream unavailable or invalid"}, status_code=502)
        finally:
            disconnect.cancel()
            if not transferred:
                await asyncio.gather(disconnect, return_exceptions=True)
                try:
                    if upstream is not None:
                        await upstream.aclose()
                finally:
                    if replica is not None:
                        pool.release(tenant, replica)

    return Starlette(
        routes=[
            Route("/v1/models", list_models),
            Route("/v1/{operation:path}", generate, methods=["POST"]),
        ]
    )
