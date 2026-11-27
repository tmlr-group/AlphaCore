import asyncio
import json

import httpx
import pytest
from alphacore_serving.control import Controller
from alphacore_serving.gateway import GatewayLimits, create_app
from alphacore_serving.pool import AdmissionError, ModelIdentity, Pool, Replica, Tenant
from starlette.requests import ClientDisconnect

MODEL = ModelIdentity("model", "weights-sha", "runtime-pin")


def run(coro):
    return asyncio.run(coro)


def deadline(seconds=2):
    return asyncio.get_running_loop().time() + seconds


def ready(pool, name="r1", identity=MODEL):
    replica = Replica(name, "http://engine/v1", identity)
    pool.add(replica)
    pool.ready(name)
    return replica


def test_fairness_capacity_identity_and_cancellation():
    async def check():
        pool = Pool({"a": Tenant(), "b": Tenant()})
        replica = ready(pool)
        first = await pool.acquire("a", MODEL, deadline())
        a = asyncio.create_task(pool.acquire("a", MODEL, deadline()))
        b = asyncio.create_task(pool.acquire("b", MODEL, deadline()))
        await asyncio.sleep(0)
        pool.release("a", first)
        assert await a is replica
        a2 = asyncio.create_task(pool.acquire("a", MODEL, deadline()))
        await asyncio.sleep(0)
        pool.release("a", replica)
        assert await b is replica
        assert not a2.done()
        a2.cancel()
        with pytest.raises(asyncio.CancelledError):
            await a2
        pool.release("b", replica)
        incompatible = ModelIdentity("model", "other-weights", "runtime-pin")
        with pytest.raises(asyncio.TimeoutError):
            await pool.acquire("a", incompatible, deadline(0.01))
        assert pool.snapshot()["tenants"] == {
            "a": {"active": 0, "queued": 0},
            "b": {"active": 0, "queued": 0},
        }

    run(check())


def test_queue_bounds_deadline_and_cancel_after_grant():
    async def check():
        pool = Pool({"a": Tenant(max_queued=1)})
        replica = ready(pool)
        await pool.acquire("a", MODEL, deadline())
        queued = asyncio.create_task(pool.acquire("a", MODEL, deadline()))
        await asyncio.sleep(0)
        with pytest.raises(AdmissionError, match="queue full"):
            await pool.acquire("a", MODEL, deadline())
        pool.release("a", replica)
        queued.cancel()  # cancel after dispatch reserved a slot, before await resumed
        with pytest.raises(asyncio.CancelledError):
            await queued
        assert replica.active == 0
        with pytest.raises(AdmissionError, match="expired"):
            await pool.acquire("a", MODEL, deadline(-1))

    run(check())


class Resource:
    def __init__(self, fail_allocate=False, fail_release=False):
        self.allocated = self.released = 0
        self.fail_allocate = fail_allocate
        self.fail_release = fail_release

    async def allocate(self):
        self.allocated += 1
        if self.fail_allocate:
            raise RuntimeError("allocation failed")

    async def release(self):
        self.released += 1
        if self.fail_release:
            self.fail_release = False
            raise RuntimeError("release failed")


def test_join_readiness_drain_stream_and_reconcile():
    async def check():
        pool = Pool({"a": Tenant(max_active=2)})
        resource = Resource()
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, json={"data": [{"id": "model"}], "model": "model"}
                )
            )
        ) as client:
            controller = Controller(pool, client)
            await controller.join(Replica("r1", "http://engine/v1", MODEL), resource)
            old = await pool.acquire("a", MODEL, deadline())
            removal = asyncio.create_task(controller.remove("r1"))
            await asyncio.sleep(0)
            assert old.state == "draining"
            assert not removal.done() and resource.released == 0
            ready(pool, "r2")
            new = await pool.acquire("a", MODEL, deadline())
            assert new.name == "r2" and old.active == 1
            pool.release("a", old)
            await removal
            assert resource.released == 1 and "r1" not in pool.replicas
            pool.release("a", new)
            with pytest.raises(ValueError, match="explicitly"):
                await controller.reconcile(desired={"not-owned"})

    run(check())


@pytest.mark.parametrize("failure", ["allocation", "identity", "timeout"])
def test_failed_join_never_routes_and_cleans_up(failure):
    async def check():
        pool = Pool({"a": Tenant()})
        resource = Resource(fail_allocate=failure == "allocation")

        def handler(request):
            if failure == "timeout":
                raise httpx.ConnectError("not ready")
            return httpx.Response(200, json={"data": [{"id": "wrong-model"}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            controller = Controller(pool, client)
            with pytest.raises((RuntimeError, ValueError, asyncio.TimeoutError)):
                await controller.join(
                    Replica("r", "http://engine/v1", MODEL), resource, timeout=0.01
                )
            assert not pool.replicas
            assert resource.released == 1

    run(check())


def test_release_failure_retains_ownership_for_reconciliation():
    async def check():
        pool = Pool({"a": Tenant()})
        resource = Resource(fail_allocate=True, fail_release=True)
        async with httpx.AsyncClient() as client:
            controller = Controller(pool, client)
            with pytest.raises(RuntimeError, match="release failed"):
                await controller.join(Replica("r", "http://engine/v1", MODEL), resource)
            assert pool.replicas["r"].state == "draining"
            await controller.reconcile(desired=set())
            assert not pool.replicas and resource.released == 2

    run(check())


def test_gateway_auth_model_policy_and_real_payload_passthrough():
    async def check():
        seen = []

        def engine(request):
            seen.append(json.loads(request.content))
            return httpx.Response(
                200, json={"model": "model", "choices": [], "usage": {"completion_tokens": 1}}
            )

        pool = Pool({"a": Tenant()})
        ready(pool)
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"secret": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                assert (await client.get("/v1/models")).status_code == 401
                headers = {"authorization": "Bearer secret"}
                assert (await client.get("/v1/models", headers=headers)).json()["data"][0][
                    "id"
                ] == "logical"
                assert (
                    await client.post(
                        "/v1/chat/completions", headers=headers, json={"model": "wrong"}
                    )
                ).status_code == 400
                response = await client.post(
                    "/v1/chat/completions",
                    headers=headers,
                    json={
                        "model": "logical",
                        "messages": [{"role": "user", "content": "hi"}],
                        "max_tokens": 7,
                        "temperature": 0.3,
                        "seed": 123,
                    },
                )
                assert response.status_code == 200 and response.json()["model"] == "logical"
                assert len(response.headers["x-request-id"]) == 32
                assert seen == [
                    {
                        "model": "model",
                        "messages": [{"role": "user", "content": "hi"}],
                        "max_tokens": 7,
                        "temperature": 0.3,
                        "seed": 123,
                    }
                ]
                assert pool.replicas["r1"].active == 0
                # The rejected model counts as a failure; /v1/models is not a generation.
                assert app.state.usage.totals() == {"a": {"requests": 2, "failed": 1}}

    run(check())


@pytest.mark.parametrize("failure", ["read", "status", "identity", "timeout"])
def test_upstream_failures_do_not_retry_dispatched_work_or_leak(failure):
    async def check():
        calls = []

        async def engine(request):
            calls.append(request)
            if failure == "read":
                raise httpx.ReadError("possibly dispatched")
            if failure == "timeout":
                await asyncio.sleep(0.1)
            return httpx.Response(503 if failure == "status" else 200, json={"model": "wrong"})

        pool = Pool({"a": Tenant()})
        ready(pool)
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            app = create_app(
                pool,
                {"logical": MODEL},
                {"secret": "a"},
                upstream,
                limits=GatewayLimits(request_seconds=0.02),
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                response = await client.post(
                    "/v1/chat/completions",
                    headers={"authorization": "Bearer secret"},
                    json={"model": "logical"},
                )
                assert response.status_code in (502, 503)
                assert len(calls) == 1 and pool.replicas["r1"].active == 0
                assert app.state.usage.totals() == {"a": {"requests": 1, "failed": 1}}

    run(check())


def test_connection_retry_changes_replica_and_stays_bounded():
    async def check():
        calls = []

        def engine(request):
            calls.append(request.url.host)
            if request.url.host == "bad":
                raise httpx.ConnectError("offline")
            return httpx.Response(200, json={"model": "model"})

        pool = Pool({"a": Tenant()})
        ready(pool, "a").url = "http://bad/v1"
        ready(pool, "b").url = "http://good/v1"
        pool.replicas["b"].external_load = 1  # make the failing replica the first choice
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"secret": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                response = await client.post(
                    "/v1/completions",
                    headers={"authorization": "Bearer secret"},
                    json={"model": "logical"},
                )
                assert response.status_code == 200 and calls == ["bad", "good"]
                assert all(r.active == 0 for r in pool.replicas.values())

    run(check())


def test_stream_is_pinned_and_released_with_identity():
    async def check():
        content = 'data: {"model":"model","choices":[]}\n\ndata: [DONE]\n\n'
        pool = Pool({"a": Tenant()})
        ready(pool)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=content))
        ) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"secret": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                response = await client.post(
                    "/v1/chat/completions",
                    headers={"authorization": "Bearer secret"},
                    json={"model": "logical", "stream": True},
                )
                assert '"model": "logical"' in response.text
                assert response.headers["x-alphacore-model-revision"] == MODEL.revision
                assert pool.replicas["r1"].active == 0
                assert app.state.usage.totals() == {"a": {"requests": 1, "failed": 0}}

    run(check())


def test_loading_is_not_ready_and_cancelled_join_releases():
    async def check():
        warming = asyncio.Event()

        async def engine(request):
            if request.method == "GET":
                return httpx.Response(200, json={"data": [{"id": "model"}]})
            warming.set()
            await asyncio.Event().wait()

        pool = Pool({"a": Tenant()})
        resource = Resource()
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
            controller = Controller(pool, client)
            join = asyncio.create_task(
                controller.join(Replica("r", "http://engine/v1", MODEL), resource)
            )
            await warming.wait()
            assert pool.replicas["r"].state == "loading"
            with pytest.raises(asyncio.TimeoutError):
                await pool.acquire("a", MODEL, deadline(0.01))
            join.cancel()
            with pytest.raises(asyncio.CancelledError):
                await join
            assert not pool.replicas and resource.released == 1

    run(check())


def test_drain_timeout_preserves_stream_and_resource_for_retry():
    async def check():
        pool = Pool({"a": Tenant()})
        resource = Resource()
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, json={"data": [{"id": "model"}], "model": "model"}
                )
            )
        ) as client:
            controller = Controller(pool, client)
            await controller.join(Replica("r", "http://engine/v1", MODEL), resource)
            lease = await pool.acquire("a", MODEL, deadline())
            with pytest.raises(asyncio.TimeoutError):
                await controller.remove("r", timeout=0.01)
            assert resource.released == 0 and lease.active == 1 and lease.state == "draining"
            pool.release("a", lease)
            await controller.reconcile(desired=set())
            assert resource.released == 1 and not pool.replicas

    run(check())


def test_stream_disconnect_closes_upstream_and_releases_slot():
    async def check():
        sent = asyncio.Event()
        closed = asyncio.Event()

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"model":"model","choices":[]}\n\n'
                await asyncio.Event().wait()

            async def aclose(self):
                closed.set()

        pool = Pool({"a": Tenant()})
        replica = ready(pool)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Body()))
        ) as client:
            app = create_app(pool, {"logical": MODEL}, {"secret": "a"}, client)
            body = json.dumps({"model": "logical", "stream": True}).encode()
            received = False

            async def receive():
                nonlocal received
                if not received:
                    received = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await sent.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                if message["type"] == "http.response.body":
                    sent.set()

            scope = {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "method": "POST",
                "path": "/v1/chat/completions",
                "raw_path": b"/v1/chat/completions",
                "query_string": b"",
                "headers": [(b"authorization", b"Bearer secret")],
                "scheme": "http",
                "server": ("gateway", 80),
                "client": ("client", 1),
            }
            await asyncio.wait_for(app(scope, receive, send), 1)
            assert closed.is_set() and replica.active == 0
            # A client hanging up is counted, but not as a failure.
            assert app.state.usage.totals() == {"a": {"requests": 1, "failed": 0}}

    run(check())


def test_stream_deadline_releases_slot_when_client_stops_reading():
    async def check():
        closed = asyncio.Event()
        body_sent = asyncio.Event()

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"model":"model","choices":[]}\n\n'
                await asyncio.Event().wait()

            async def aclose(self):
                closed.set()

        pool = Pool({"a": Tenant()})
        replica = ready(pool)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Body()))
        ) as client:
            app = create_app(
                pool,
                {"logical": MODEL},
                {"secret": "a"},
                client,
                limits=GatewayLimits(request_seconds=0.1),
            )
            body = json.dumps({"model": "logical", "stream": True}).encode()
            received = False

            async def receive():
                nonlocal received
                if not received:
                    received = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await asyncio.Event().wait()

            async def send(message):
                if message["type"] == "http.response.body":
                    body_sent.set()
                    await asyncio.Event().wait()

            scope = {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "method": "POST",
                "path": "/v1/chat/completions",
                "raw_path": b"/v1/chat/completions",
                "query_string": b"",
                "headers": [(b"authorization", b"Bearer secret")],
                "scheme": "http",
                "server": ("gateway", 80),
                "client": ("client", 1),
            }
            task = asyncio.create_task(app(scope, receive, send))
            try:
                await asyncio.wait_for(body_sent.wait(), 0.5)
                done, _ = await asyncio.wait({task}, timeout=0.5)
                assert task in done
                with pytest.raises((asyncio.TimeoutError, ClientDisconnect)):
                    task.result()
                assert closed.is_set() and replica.active == 0
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    run(check())


def test_owned_process_allocation_and_idempotent_cleanup(tmp_path):
    import sys

    from alphacore_serving.backends import ProcessResource

    async def check():
        resource = ProcessResource(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            log_path=tmp_path / "engine.log",
            stop_seconds=0.1,
        )
        await resource.allocate()
        process = resource.process
        assert process is not None and process.returncode is None
        await resource.release()
        await resource.release()
        assert process.returncode is not None and resource.process is None

    run(check())


def test_owned_process_signals_precede_reaping(tmp_path, monkeypatch):
    import os
    import signal
    import sys

    from alphacore_serving.backends import ProcessResource

    async def check():
        log_path = tmp_path / "engine.log"
        resource = ProcessResource(
            [sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(30)"],
            log_path=log_path,
            stop_seconds=1,
        )
        await resource.allocate()
        process = resource.process
        signals = []
        original = os.killpg

        def witness(pgid, sig):
            if sig:
                signals.append((sig, process.returncode))
                if process.returncode is not None:
                    return
            return original(pgid, sig)

        monkeypatch.setattr(os, "killpg", witness)
        try:

            async def wait_for_ready():
                while "ready" not in log_path.read_text():
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_for_ready(), 3)
        finally:
            await resource.release()
        assert process.returncode == -signal.SIGTERM
        assert signals == [(signal.SIGTERM, None), (signal.SIGKILL, None)]

    run(check())


def test_backlogged_tenant_cannot_starve_another_tenant():
    async def check():
        pool = Pool({"a": Tenant(max_active=5), "b": Tenant()})
        replica = ready(pool)
        await pool.acquire("a", MODEL, deadline())
        queued_a = [asyncio.create_task(pool.acquire("a", MODEL, deadline())) for _ in range(3)]
        queued_b = asyncio.create_task(pool.acquire("b", MODEL, deadline()))
        await asyncio.sleep(0)
        pool.release("a", replica)
        assert await queued_a[0] is replica
        pool.release("a", replica)
        assert await queued_b is replica
        assert not queued_a[1].done()
        pool.release("b", replica)
        assert await queued_a[1] is replica
        pool.release("a", replica)
        assert await queued_a[2] is replica
        pool.release("a", replica)

    run(check())


def test_disconnected_queued_request_is_cancelled_without_dispatch():
    async def check():
        pool = Pool({"a": Tenant()})
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: pytest.fail("disconnected request must not reach an engine")
            )
        ) as client:
            app = create_app(pool, {"logical": MODEL}, {"secret": "a"}, client)
            body = json.dumps({"model": "logical"}).encode()
            received = False

            async def receive():
                nonlocal received
                if not received:
                    received = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await asyncio.sleep(0.01)
                return {"type": "http.disconnect"}

            async def send(message):
                pass

            scope = {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "method": "POST",
                "path": "/v1/chat/completions",
                "raw_path": b"/v1/chat/completions",
                "query_string": b"",
                "headers": [(b"authorization", b"Bearer secret")],
                "scheme": "http",
                "server": ("gateway", 80),
                "client": ("client", 1),
            }
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(app(scope, receive, send), 1)
            assert pool.snapshot()["tenants"]["a"] == {"active": 0, "queued": 0}

    run(check())


def test_cancel_during_process_release_preserves_cleanup_owner(tmp_path):
    import sys

    from alphacore_serving.backends import ProcessResource

    async def check():
        log_path = tmp_path / "engine.log"
        resource = ProcessResource(
            [
                sys.executable,
                "-c",
                "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                "print('ready', flush=True); time.sleep(30)",
            ],
            log_path=log_path,
            stop_seconds=0.2,
        )
        await resource.allocate()
        process = resource.process
        try:

            async def wait_for_ready():
                while "ready" not in log_path.read_text():
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_for_ready(), 3)
            release = asyncio.create_task(resource.release())
            await asyncio.sleep(0)
            release.cancel()
            with pytest.raises(asyncio.CancelledError):
                await release
        finally:
            await asyncio.gather(resource.release(), resource.release())
        assert process.returncode is not None and resource.process is None

    run(check())


def test_real_http_process_join_and_removal(tmp_path):
    """Constructed HTTP engine; verifies owned OS lifecycle, not model quality."""
    import socket
    import sys

    from alphacore_serving.backends import ProcessResource

    worker = tmp_path / "engine.py"
    worker.write_text("""import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond({"data": [{"id": "model"}]})
    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.respond({"model": "model", "choices": []})
    def respond(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
""")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    async def check():
        pool = Pool({"a": Tenant()})
        resource = ProcessResource(
            [sys.executable, str(worker), str(port)], log_path=tmp_path / "server.log"
        )
        async with httpx.AsyncClient(trust_env=False) as client:
            controller = Controller(pool, client)
            try:
                await controller.join(
                    Replica("owned", f"http://127.0.0.1:{port}/v1", MODEL), resource, timeout=5
                )
                process = resource.process
                assert pool.replicas["owned"].state == "ready"
                await controller.remove("owned", timeout=2)
                assert process.returncode is not None and not pool.replicas
            finally:
                await resource.release()

    run(check())


def test_tokenize_routes_to_engine_root_without_a_tenant_slot():
    async def check():
        seen = []

        def engine(request):
            seen.append((str(request.url), json.loads(request.content)))
            if request.url.host == "down":
                raise httpx.ConnectError("refused")
            if request.url.path == "/detokenize":
                return httpx.Response(400, json={"error": {"message": "bad tokens"}})
            return httpx.Response(200, json={"count": 2, "max_model_len": 8, "tokens": [1, 2]})

        pool = Pool({"a": Tenant(max_active=1)})
        replica = ready(pool)
        replica.active = 1  # The tenant's only slot is busy; tokenizing must not wait.
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"secret": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                headers = {"authorization": "Bearer secret"}
                body = {"model": "logical", "prompt": "hi"}
                assert (await client.post("/tokenize", json=body)).status_code == 401
                bad = await client.post("/tokenize", headers=headers, json={"model": "x"})
                assert bad.status_code == 400
                response = await client.post("/tokenize", headers=headers, json=body)
                assert response.status_code == 200 and response.json()["count"] == 2
                assert seen == [("http://engine/tokenize", {"model": "model", "prompt": "hi"})]
                response = await client.post(
                    "/detokenize", headers=headers, json={"model": "logical", "tokens": [1]}
                )
                assert response.status_code == 400 and "bad tokens" in response.text
                # A refused connection moves on to another ready replica.
                pool.replicas["r1"].state = "draining"
                down = Replica("r2", "http://down/v1", MODEL)
                pool.add(down)
                pool.ready("r2")
                assert (
                    await client.post("/tokenize", headers=headers, json=body)
                ).status_code == 503
                ready(pool, "r3")
                response = await client.post("/tokenize", headers=headers, json=body)
                assert response.status_code == 200
                assert pool.replicas["r1"].active == 1 and pool.replicas["r3"].active == 0

    run(check())
