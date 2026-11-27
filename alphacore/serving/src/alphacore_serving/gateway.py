"""Authenticated OpenAI-compatible transport; engine-internal scheduling stays upstream."""

import asyncio
import json
import logging
import math
import secrets
from dataclasses import dataclass
from uuid import uuid4

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Route

from .pool import AdmissionError, ModelIdentity, Pool
from .qpool import render
from .usage import Usage

# Requests that share this header value prefer the same replica, so a conversation
# keeps reusing the engine's prefix cache. Values are scoped to the caller's tenant.
AFFINITY_HEADER = "x-conversation-id"
_MAX_ERROR_BYTES = 64 * 1024
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class GatewayLimits:
    request_seconds: float = 120
    max_body_bytes: int = 1024 * 1024
    connect_retries: int = 1
    # Stop routing to a replica whose connection was refused. Only enable this with an
    # EndpointMonitor, which removes the drained replica and rejoins it on recovery.
    drain_on_connect_error: bool = False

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
    admin_tenants: frozenset[str] = frozenset(),
):
    """The caller owns and closes the HTTP client and controller.

    Credentials map opaque bearer keys to deployment-owned tenant IDs. The mapping is
    read on every request, so the caller may rotate keys by updating it in place
    (adding any new tenant to the pool first). `app.state.models` and
    `app.state.limits` are also read per request and may be replaced; requests in
    progress keep the values they started with. `/status` additionally reports every
    tenant's counters to tenants in `app.state.admin_tenants`. When the caller sets
    `app.state.pool_status` to an async callable taking "local" or "pool", the
    unauthenticated `GET /pool/status` serves its report (`?scope=local`,
    `?format=text`); keep such a gateway on a loopback or otherwise trusted address,
    because the report names tenants and GPU users. Only configured logical model IDs
    are accepted; requests never supply replica URLs. Use one ASGI worker for this
    in-memory controller. TLS belongs at deployment. `app.state.usage` counts each
    tenant's generation requests and failures over the last day.
    """
    if not models or not credentials or not all(credentials):
        raise ValueError("models and nonempty bearer credentials are required")
    if set(credentials.values()) - pool.tenants.keys():
        raise ValueError("credentials reference an unknown tenant")

    def authenticate(request):
        supplied = request.headers.get("authorization", "")
        for key, tenant in credentials.items():
            if secrets.compare_digest(supplied.encode(), f"Bearer {key}".encode()):
                return tenant
        return None

    async def list_models(request):
        models = request.app.state.models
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

    async def status(request):
        tenant = authenticate(request)
        if tenant is None:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        snapshot = pool.snapshot()
        # Report shared replica load and only the caller's own tenant counters, except
        # to administrators, who also see every tenant's running and queued requests.
        body = {"replicas": snapshot["replicas"], "tenant": snapshot["tenants"][tenant]}
        if tenant in request.app.state.admin_tenants:
            body["tenants"] = snapshot["tenants"]
        return JSONResponse(body)

    async def pool_status(request):
        provider = request.app.state.pool_status
        if provider is None:
            return JSONResponse({"error": "pool status is not enabled"}, status_code=404)
        query = request.query_params
        report = await provider("local" if query.get("scope") == "local" else "pool")
        if query.get("format") != "text" or query.get("scope") == "local":
            return JSONResponse(report)
        section = query.get("section", "all")
        if section not in {"all", "pool", "gpu"}:
            return JSONResponse({"error": "section must be all, pool or gpu"}, status_code=400)
        return PlainTextResponse(render(report, section, query.get("host")))

    async def read_payload(request, models, limits, deadline):
        """The JSON body naming a configured logical model; raises ValueError,
        TypeError or TimeoutError for anything else."""
        body = bytearray()

        async def read_body():
            async for chunk in request.stream():
                if len(body) + len(chunk) > limits.max_body_bytes:
                    raise ValueError("request body too large")
                body.extend(chunk)

        await asyncio.wait_for(read_body(), deadline - asyncio.get_running_loop().time())
        payload = json.loads(body)
        if not isinstance(payload, dict) or payload.get("model") not in models:
            raise ValueError("unknown logical model")
        return payload

    async def tokenizer(request: Request):
        # vLLM's /tokenize and /detokenize run its tokenizer outside the batch, so they
        # take no tenant slot and may go to any ready replica of the model.
        operation = request.url.path.lstrip("/")
        tenant = authenticate(request)
        status, replica = 401, None
        loop_time = asyncio.get_running_loop().time
        started = loop_time()
        try:
            if tenant is None:
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            models, limits = request.app.state.models, request.app.state.limits
            deadline = started + limits.request_seconds
            try:
                payload = await read_payload(request, models, limits, deadline)
            except (ValueError, TypeError, asyncio.TimeoutError):
                status = 400
                return JSONResponse({"error": "invalid or expired request"}, status_code=400)
            identity = models[payload["model"]]
            payload["model"] = identity.name
            excluded = set()
            for _ in range(limits.connect_retries + 1):
                replica = pool.pick(identity, frozenset(excluded))
                if replica is None:
                    break
                # Replica URLs name the OpenAI root (".../v1"); these routes sit above it.
                base = replica.url.rstrip("/").removesuffix("/v1")
                try:
                    upstream = await asyncio.wait_for(
                        client.post(f"{base}/{operation}", json=payload), deadline - loop_time()
                    )
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    excluded.add(replica.name)
                    continue
                try:
                    detail = upstream.json()
                except ValueError:
                    detail = None
                if not isinstance(detail, dict):
                    status = 502
                    return JSONResponse(
                        {"error": "upstream unavailable or invalid"}, status_code=502
                    )
                status = upstream.status_code
                return JSONResponse(detail, status_code=status)
            status = 503
            return JSONResponse({"error": "no ready replica"}, status_code=503)
        except asyncio.TimeoutError:
            status = 503
            return JSONResponse({"error": "request deadline exceeded"}, status_code=503)
        except httpx.HTTPError:
            status = 502
            return JSONResponse({"error": "upstream unavailable or invalid"}, status_code=502)
        finally:
            log.info(
                "request %s tenant=%s replica=%s status=%s seconds=%.2f",
                operation,
                tenant,
                replica.name if replica else None,
                status,
                loop_time() - started,
            )

    async def generate(request: Request):
        # One metadata line per request (never payloads); streams log when they end.
        request_id = uuid4().hex
        record = {"tenant": None, "replica": None, "streamed": False}
        started = asyncio.get_running_loop().time()

        def access(status):
            if record["tenant"] is not None:
                # Failures: error statuses and cut streams; a client hanging up is not one.
                failed = status != "client-disconnected" and not str(status).startswith("2")
                request.app.state.usage.record(record["tenant"], failed)
            log.info(
                "request %s id=%s tenant=%s replica=%s status=%s seconds=%.2f",
                request.path_params["operation"],
                request_id,
                record["tenant"],
                record["replica"],
                status,
                asyncio.get_running_loop().time() - started,
            )

        record["access"] = access
        try:
            response = await _generate(request, record)
        except asyncio.CancelledError:
            access("client-disconnected")
            raise
        response.headers["x-request-id"] = request_id
        if not record["streamed"]:
            access(response.status_code)
        return response

    async def _generate(request: Request, record: dict):
        models = request.app.state.models
        limits = request.app.state.limits
        if request.path_params["operation"] not in {"chat/completions", "completions"}:
            return JSONResponse({"error": "unknown operation"}, status_code=404)
        tenant = authenticate(request)
        if tenant is None:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        record["tenant"] = tenant
        loop = asyncio.get_running_loop()
        deadline = loop.time() + limits.request_seconds
        try:
            payload = await read_payload(request, models, limits, deadline)
            if "stream" in payload and not isinstance(payload["stream"], bool):
                raise ValueError("stream must be a boolean")
        except (ValueError, TypeError, asyncio.TimeoutError):
            return JSONResponse({"error": "invalid or expired request"}, status_code=400)
        logical_model = payload["model"]
        identity = models[logical_model]
        session = request.headers.get(AFFINITY_HEADER)
        affinity = f"{tenant}\0{session}" if session else None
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
                replica = await pool.acquire(
                    tenant, identity, deadline, frozenset(excluded), affinity
                )
                record["replica"] = replica.name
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
                    if limits.drain_on_connect_error and replica.state == "ready":
                        pool.drain(replica.name)
                    pool.release(tenant, replica)
                    replica = None
                    if attempt == limits.connect_retries:
                        raise
            if upstream.status_code != 200:
                # Relay the engine's JSON error (e.g. context length) so callers can act.
                raw = await asyncio.wait_for(upstream.aread(), deadline - loop.time())
                try:
                    detail = json.loads(raw) if len(raw) <= _MAX_ERROR_BYTES else None
                except ValueError:
                    detail = None
                if not isinstance(detail, dict):
                    detail = {"error": "upstream rejected request"}
                return JSONResponse(detail, status_code=upstream.status_code)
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
                try:
                    while True:
                        try:
                            line = await asyncio.wait_for(
                                iterator.__anext__(), deadline - loop.time()
                            )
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
                except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as error:
                    # End with an in-band error event: OpenAI-compatible clients raise on
                    # it instead of mistaking a cut stream for a complete response.
                    record["interrupted"] = True
                    message = f"stream interrupted: {type(error).__name__}"
                    detail = {"message": message, "type": "upstream_error", "code": 502}
                    yield ("data: " + json.dumps({"error": detail}) + "\n\n").encode()

            class LeasedStream(StreamingResponse):
                async def __call__(self, scope, receive, send):
                    async def send_with_deadline(message):
                        await asyncio.wait_for(send(message), deadline - loop.time())

                    outcome = "stream-interrupted"
                    try:
                        # A client that stops reading can block ASGI writes even
                        # when waiting for the next upstream frame is bounded.
                        await super().__call__(scope, receive, send_with_deadline)
                        outcome = "stream-interrupted" if record.get("interrupted") else "200"
                    finally:
                        try:
                            await upstream.aclose()
                        finally:
                            pool.release(tenant, replica)
                            record["access"](outcome)

            response = LeasedStream(stream(), media_type="text/event-stream")
            response.headers["x-alphacore-model-revision"] = identity.revision
            response.headers["x-alphacore-replica"] = replica.name
            disconnect.cancel()
            await asyncio.gather(disconnect, return_exceptions=True)
            transferred = True
            record["streamed"] = True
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

    app = Starlette(
        routes=[
            Route("/v1/models", list_models),
            Route("/status", status),
            Route("/pool/status", pool_status),
            Route("/tokenize", tokenizer, methods=["POST"]),
            Route("/detokenize", tokenizer, methods=["POST"]),
            Route("/v1/{operation:path}", generate, methods=["POST"]),
        ]
    )
    app.state.models = dict(models)
    app.state.limits = limits
    app.state.admin_tenants = frozenset(admin_tenants)
    app.state.pool_status = None
    app.state.usage = Usage()
    return app
