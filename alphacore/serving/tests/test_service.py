import asyncio
import json
import os
import socket
import stat
import subprocess
import sys

import httpx
import pytest
import uvicorn
from alphacore_serving.control import Controller
from alphacore_serving.gateway import create_app
from alphacore_serving.monitor import EndpointMonitor, EndpointSpec, MonitorSettings, engine_load
from alphacore_serving.pool import ModelIdentity, Pool, Replica, Tenant
from alphacore_serving.service import add_key, load_config, serve
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Route

MODEL = ModelIdentity("model", "weights-sha", "runtime-pin")
METRICS = """# HELP vllm:num_requests_running Number of requests in model execution batches.
# TYPE vllm:num_requests_running gauge
vllm:num_requests_running{engine="0",model_name="model"} 3.0
vllm:num_requests_running{engine="1",model_name="model"} 1.0
vllm:num_requests_waiting{engine="0",model_name="model"} 2.0
vllm:num_requests_waiting_by_reason{engine="0",reason="capacity"} 9.0
vllm:kv_cache_usage_perc{engine="0",model_name="model"} 0.5
"""


def run(coro):
    return asyncio.run(coro)


def deadline(seconds=2):
    return asyncio.get_running_loop().time() + seconds


def pool_with(names, **options):
    pool = Pool({"a": Tenant(max_active=100, max_queued=100)}, **options)
    for name in names:
        pool.add(Replica(name, f"http://{name}/v1", MODEL, capacity=100))
        pool.ready(name)
    return pool


def state(pool, name):
    replica = pool.replicas.get(name)
    return None if replica is None else replica.state


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_engine_load_sums_running_and_waiting_across_engines():
    assert engine_load(METRICS) == 6
    with pytest.raises(ValueError, match="gauges"):
        engine_load("vllm:num_requests_running 1\n")


def test_affinity_is_shared_by_independent_pools_and_yields_to_load():
    async def check():
        names = ["r1", "r2", "r3", "r4"]
        first, second = pool_with(names), pool_with(list(reversed(names)))
        chosen = {}
        for session in map(str, range(40)):
            one = await first.acquire("a", MODEL, deadline(), affinity=session)
            two = await second.acquire("a", MODEL, deadline(), affinity=session)
            assert one.name == two.name
            first.release("a", one)
            second.release("a", two)
            chosen[session] = one.name
        assert set(chosen.values()) == set(names)

        # A busy preferred replica keeps the session until it exceeds the slack.
        session, preferred = next(iter(chosen.items()))
        pool = pool_with(names, affinity_slack=8)
        pool.replicas[preferred].external_load = 8
        assert (await pool.acquire("a", MODEL, deadline(), affinity=session)).name == preferred
        pool.replicas[preferred].external_load = 20
        moved = await pool.acquire("a", MODEL, deadline(), affinity=session)
        assert moved.name != preferred

        # Without affinity, external load from peer gateways steers selection.
        pool = pool_with(["r1", "r2"])
        pool.replicas["r1"].external_load = 5
        assert (await pool.acquire("a", MODEL, deadline())).name == "r2"

    run(check())


def test_monitor_recycles_failed_engine_and_publishes_external_load():
    async def check():
        healthy = {"value": True}

        def engine(request):
            if not healthy["value"]:
                raise httpx.ConnectError("engine offline")
            if request.url.path == "/metrics":
                return httpx.Response(200, text=METRICS)
            return httpx.Response(200, json={"data": [{"id": "model"}], "model": "model"})

        pool = Pool({"a": Tenant()})
        settings = MonitorSettings(
            interval_seconds=0.01, failure_threshold=2, drain_seconds=1, absent_seconds=0.01
        )
        spec = EndpointSpec("r1", "http://engine:8000/v1", MODEL, capacity=4)
        assert spec.probe_url("metrics") == "http://engine:8000/metrics"
        assert spec.probe_url("server_load") == "http://engine:8000/load"
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
            monitor = EndpointMonitor(Controller(pool, client), client, [spec], settings)
            task = asyncio.create_task(monitor.run())

            async def until(condition):
                for _ in range(500):
                    if condition():
                        return
                    await asyncio.sleep(0.01)
                raise AssertionError("monitor did not reach the expected state")

            try:
                await until(lambda: state(pool, "r1") == "ready")
                lease = await pool.acquire("a", MODEL, deadline())
                await until(lambda: pool.replicas["r1"].external_load == 5)
                healthy["value"] = False
                await until(lambda: state(pool, "r1") == "draining")
                await asyncio.sleep(0.05)
                assert "r1" in pool.replicas  # an active lease defers removal
                pool.release("a", lease)
                await until(lambda: "r1" not in pool.replicas)
                healthy["value"] = True
                await until(lambda: state(pool, "r1") == "ready")
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    run(check())


def test_gateway_routes_by_conversation_and_relays_engine_errors():
    async def check():
        def engine(request):
            if json.loads(request.content).get("max_tokens") == 10**9:
                error = {"error": {"message": "maximum context length exceeded", "code": 400}}
                return httpx.Response(400, json=error)
            return httpx.Response(200, json={"model": "model", "choices": []})

        pool = pool_with(["r1", "r2", "r3"])
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"k1": "a", "k2": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                for key in ("k1", "k2"):
                    response = await client.post(
                        "/v1/chat/completions",
                        headers={"authorization": f"Bearer {key}", "x-conversation-id": "s"},
                        json={"model": "logical"},
                    )
                    assert response.status_code == 200
                response = await client.post(
                    "/v1/chat/completions",
                    headers={"authorization": "Bearer k1"},
                    json={"model": "logical", "max_tokens": 10**9},
                )
                assert response.status_code == 400
                assert "context length" in response.json()["error"]["message"]
                assert (await client.get("/status")).status_code == 401
                status = (
                    await client.get("/status", headers={"authorization": "Bearer k1"})
                ).json()
                assert status["tenant"] == {"active": 0, "queued": 0}
                assert set(status["replicas"]) == {"r1", "r2", "r3"}
                assert "url" not in status["replicas"]["r1"]

    run(check())


def test_conversation_preference_is_identical_for_two_gateways():
    async def check():
        hits = []

        def engine(request):
            hits.append(request.url.host)
            return httpx.Response(200, json={"model": "model", "choices": []})

        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            for order in (["r1", "r2", "r3"], ["r3", "r1", "r2"]):
                app = create_app(pool_with(order), {"logical": MODEL}, {"k": "a"}, upstream)
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app), base_url="http://gateway"
                ) as client:
                    for session in ("x", "y", "z", "x"):
                        await client.post(
                            "/v1/chat/completions",
                            headers={"authorization": "Bearer k", "x-conversation-id": session},
                            json={"model": "logical"},
                        )
        assert hits[:4] == hits[4:] and hits[0] == hits[3]

    run(check())


def test_credentials_must_be_private_and_add_key_creates_owner_only_file(tmp_path):
    credentials = tmp_path / "keys.json"
    key = add_key(credentials, "alice")
    assert key.startswith("sk-") and key.endswith("-alice") and len(key) > 46
    assert stat.S_IMODE(credentials.stat().st_mode) == 0o600
    assert json.loads(credentials.read_text()) == {key: "alice"}
    second = add_key(credentials, "bob")
    assert json.loads(credentials.read_text()) == {key: "alice", second: "bob"}

    config = tmp_path / "gateway.json"
    config.write_text(
        json.dumps(
            {
                "port": 1,
                "credentials": "keys.json",
                "models": {"logical": {"name": "m", "revision": "r", "runtime": "v"}},
                "replicas": [{"name": "r1", "url": "http://e/v1", "model": "logical"}],
            }
        )
    )
    assert load_config(config).credentials == {key: "alice", second: "bob"}
    os.chmod(credentials, 0o644)
    with pytest.raises(ValueError, match="0600"):
        load_config(config)


def test_served_gateway_injects_upstream_key_and_streams(tmp_path):
    async def check():
        seen_auth = []

        async def chat(request):
            seen_auth.append(request.headers.get("authorization"))
            payload = await request.json()
            if payload.get("stream"):
                body = 'data: {"model":"engine-model","choices":[]}\n\ndata: [DONE]\n\n'
                return StreamingResponse(iter([body]), media_type="text/event-stream")
            return JSONResponse({"model": "engine-model", "choices": []})

        engine = Starlette(
            routes=[
                Route("/v1/models", lambda r: JSONResponse({"data": [{"id": "engine-model"}]})),
                Route("/v1/chat/completions", chat, methods=["POST"]),
                Route("/metrics", lambda r: PlainTextResponse(METRICS)),
            ]
        )
        engine_port = free_port()
        engine_server = uvicorn.Server(
            uvicorn.Config(engine, port=engine_port, log_level="warning", lifespan="off")
        )
        engine_task = asyncio.create_task(engine_server.serve())

        port = free_port()
        key = add_key(tmp_path / "keys.json", "alice")
        upstream = tmp_path / "upstream.key"
        upstream.write_text("internal-secret\n")
        upstream.chmod(0o600)
        (tmp_path / "gateway.json").write_text(
            json.dumps(
                {
                    "port": port,
                    "credentials": "keys.json",
                    "upstream_key": "upstream.key",
                    "models": {
                        "logical": {"name": "engine-model", "revision": "r", "runtime": "v"}
                    },
                    "replicas": [
                        {
                            "name": "e1",
                            "url": f"http://127.0.0.1:{engine_port}/v1",
                            "model": "logical",
                            "capacity": 8,
                        }
                    ],
                    "monitor": {"interval_seconds": 0.05, "absent_seconds": 0.05},
                }
            )
        )
        gateway_task = asyncio.create_task(serve(load_config(tmp_path / "gateway.json")))
        headers = {"authorization": f"Bearer {key}"}
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                for _ in range(200):
                    try:
                        status = (await client.get("/status", headers=headers)).json()
                    except httpx.ConnectError:
                        status = {"replicas": {}}
                    if status["replicas"].get("e1", {}).get("state") == "ready":
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise AssertionError("gateway never admitted the engine")
                response = await client.post(
                    "/v1/chat/completions", headers=headers, json={"model": "logical"}
                )
                assert response.json()["model"] == "logical"
                response = await client.post(
                    "/v1/chat/completions",
                    headers=headers,
                    json={"model": "logical", "stream": True},
                )
                assert '"model": "logical"' in response.text and "[DONE]" in response.text
            assert seen_auth and set(seen_auth) == {"Bearer internal-secret"}
        finally:
            gateway_task.cancel()
            await asyncio.gather(gateway_task, return_exceptions=True)
            engine_server.should_exit = True
            await engine_task

    run(check())


def test_server_load_probe_reads_vllm_load_endpoint():
    async def check():
        loads = {"value": {"server_load": 7}}

        def engine(request):
            if request.url.path == "/load":
                return httpx.Response(200, json=loads["value"])
            if request.url.path == "/metrics":
                raise AssertionError("server_load mode must not fetch /metrics")
            return httpx.Response(200, json={"data": [{"id": "model"}], "model": "model"})

        pool = Pool({"a": Tenant()})
        settings = MonitorSettings(
            interval_seconds=0.01,
            failure_threshold=2,
            absent_seconds=0.01,
            load_source="server_load",
        )
        spec = EndpointSpec("r1", "http://engine/v1", MODEL, capacity=4)
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
            task = asyncio.create_task(
                EndpointMonitor(Controller(pool, client), client, [spec], settings).run()
            )
            try:
                for _ in range(300):
                    if state(pool, "r1") == "ready" and pool.replicas["r1"].external_load == 7:
                        break
                    await asyncio.sleep(0.01)
                assert pool.replicas["r1"].external_load == 7
                loads["value"] = {"unexpected": True}  # malformed load counts as a failed probe
                for _ in range(300):
                    if state(pool, "r1") != "ready":
                        break
                    await asyncio.sleep(0.01)
                assert state(pool, "r1") in (None, "draining")
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    run(check())
    with pytest.raises(ValueError, match="load_source"):
        MonitorSettings(load_source="other")


def test_equal_loads_are_spread_rather_than_ordered_by_name():
    async def check():
        chosen = set()
        for _ in range(40):
            pool = pool_with(["r1", "r2", "r3", "r4"])
            chosen.add((await pool.acquire("a", MODEL, deadline())).name)
        assert len(chosen) >= 3

    run(check())


def test_credentials_reload_in_place_and_keep_old_keys_on_invalid_file(tmp_path):
    from alphacore_serving.service import watch_credentials

    async def check():
        path = tmp_path / "keys.json"
        first = add_key(path, "alice")
        credentials = json.loads(path.read_text())
        pool = Pool({"alice": Tenant()})
        task = asyncio.create_task(watch_credentials(path, credentials, pool, Tenant(), 0.01))
        await asyncio.sleep(0.05)  # let the watcher record the initial file state

        async def until(condition):
            for _ in range(300):
                if condition():
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("credentials were not reloaded")

        try:
            second = add_key(path, "bob")
            os.utime(path, ns=(1, 1))  # force a distinct mtime on coarse filesystems
            await until(lambda: second in credentials)
            assert credentials == {first: "alice", second: "bob"} and "bob" in pool.tenants
            path.write_text("not json")
            os.utime(path, ns=(2, 2))
            await asyncio.sleep(0.1)
            assert credentials == {first: "alice", second: "bob"}
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(check())


def test_each_request_logs_one_metadata_line(caplog):
    async def check():
        def engine(request):
            if request.url.path.endswith("/completions") and b'"stream": true' in request.content:
                return httpx.Response(200, content='data: {"model":"model"}\n\ndata: [DONE]\n\n')
            return httpx.Response(200, json={"model": "model", "choices": []})

        pool = pool_with(["r1"])
        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"k": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                headers = {"authorization": "Bearer k"}
                nonstreamed = await client.post(
                    "/v1/chat/completions", headers=headers, json={"model": "logical"}
                )
                streamed = await client.post(
                    "/v1/chat/completions",
                    headers=headers,
                    json={"model": "logical", "stream": True},
                )
                unauthorized = await client.post("/v1/chat/completions", json={"model": "logical"})
                return nonstreamed, streamed, unauthorized

    with caplog.at_level("INFO", logger="alphacore_serving.gateway"):
        responses = run(check())
    request_ids = [response.headers["x-request-id"] for response in responses]
    assert len(set(request_ids)) == 3
    lines = [record.getMessage() for record in caplog.records]
    assert len(lines) == 3
    metadata = (
        "tenant=a replica=r1 status=200",
        "tenant=a replica=r1 status=200",
        "tenant=None replica=None status=401",
    )
    for line, request_id, expected in zip(lines, request_ids, metadata, strict=True):
        assert line.startswith(f"request chat/completions id={request_id} {expected}")
    assert all("logical" not in line for line in lines)


def test_interrupted_upstream_stream_ends_with_error_event(caplog):
    async def check():
        class Broken(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"model":"model","choices":[{"delta":{"content":"hi"}}]}\n\n'
                raise httpx.RemoteProtocolError("peer closed connection")

        pool = pool_with(["r1"])
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Broken()))
        ) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"k": "a"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                response = await client.post(
                    "/v1/chat/completions",
                    headers={"authorization": "Bearer k"},
                    json={"model": "logical", "stream": True},
                )
        events = [line for line in response.text.splitlines() if line.startswith("data:")]
        assert '"content": "hi"' in events[0]
        assert json.loads(events[-1][5:])["error"]["type"] == "upstream_error"
        assert "[DONE]" not in response.text
        assert pool.replicas["r1"].active == 0

    with caplog.at_level("INFO", logger="alphacore_serving.gateway"):
        run(check())
    assert "status=stream-interrupted" in caplog.records[-1].getMessage()


def test_refused_replica_is_drained_when_enabled():
    async def check():
        from alphacore_serving.gateway import GatewayLimits

        def engine(request):
            if request.url.host == "r1":
                raise httpx.ConnectError("refused")
            return httpx.Response(200, json={"model": "model", "choices": []})

        for drain in (False, True):
            pool = pool_with(["r1", "r2"])
            pool.replicas["r2"].external_load = 1  # make the refusing replica the first choice
            async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as upstream:
                limits = GatewayLimits(connect_retries=2, drain_on_connect_error=drain)
                app = create_app(pool, {"logical": MODEL}, {"k": "a"}, upstream, limits=limits)
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app), base_url="http://gateway"
                ) as client:
                    response = await client.post(
                        "/v1/chat/completions",
                        headers={"authorization": "Bearer k"},
                        json={"model": "logical"},
                    )
            assert response.status_code == 200
            assert pool.replicas["r1"].state == ("draining" if drain else "ready")

    run(check())


def test_monitor_update_adds_resizes_rebinds_and_drains_removed_replicas():
    async def check():
        def engine(request):
            if request.url.path == "/load":
                return httpx.Response(200, json={"server_load": 0})
            return httpx.Response(200, json={"data": [{"id": "model"}], "model": "model"})

        pool = Pool({"a": Tenant(max_active=10)})
        settings = MonitorSettings(
            interval_seconds=0.01,
            absent_seconds=0.01,
            drain_seconds=0.05,
            load_source="server_load",
        )
        r1 = EndpointSpec("r1", "http://one/v1", MODEL, capacity=4)
        r2 = EndpointSpec("r2", "http://two/v1", MODEL, capacity=4)

        async def until(condition):
            for _ in range(500):
                if condition():
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("monitor did not reach the expected state")

        async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
            monitor = EndpointMonitor(Controller(pool, client), client, [r1], settings)
            task = asyncio.create_task(monitor.run())
            try:
                await until(lambda: state(pool, "r1") == "ready")
                monitor.update([r1, r2], settings)
                await until(lambda: state(pool, "r2") == "ready")

                original = pool.replicas["r1"]
                monitor.update(
                    [EndpointSpec("r1", "http://one/v1", MODEL, capacity=9), r2], settings
                )
                assert pool.replicas["r1"] is original and original.capacity == 9

                lease = await pool.acquire("a", MODEL, deadline())
                held = pool.replicas[lease.name]
                kept = r2 if held.name == "r1" else r1
                monitor.update([kept], settings)
                await until(lambda: state(pool, held.name) == "draining")
                await asyncio.sleep(0.1)
                assert held.name in pool.replicas  # the live lease keeps it until release
                pool.release("a", lease)
                await until(lambda: held.name not in pool.replicas)

                moved = EndpointSpec(kept.name, "http://moved/v1", MODEL, capacity=4)
                monitor.update([moved], settings)
                await until(
                    lambda: (
                        pool.replicas.get(kept.name, None) is not None
                        and pool.replicas[kept.name].url == "http://moved/v1"
                        and state(pool, kept.name) == "ready"
                    )
                )
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            assert not [t for t in monitor._tasks() if not t.done()]

    run(check())


def test_served_gateway_applies_configuration_edits_while_running(socket_dir):
    tmp_path = socket_dir

    async def check():
        async def chat(request):
            return JSONResponse({"model": "engine-model", "choices": []})

        engine = Starlette(
            routes=[
                Route("/v1/models", lambda r: JSONResponse({"data": [{"id": "engine-model"}]})),
                Route("/v1/chat/completions", chat, methods=["POST"]),
                Route("/load", lambda r: JSONResponse({"server_load": 0})),
            ]
        )
        engine_port, port = free_port(), free_port()
        engine_server = uvicorn.Server(
            uvicorn.Config(engine, port=engine_port, log_level="warning", lifespan="off")
        )
        engine_task = asyncio.create_task(engine_server.serve())
        key = add_key(tmp_path / "keys.json", "alice")
        path = tmp_path / "gateway.json"

        def write(**changes):
            raw = {
                "port": port,
                "credentials": "keys.json",
                "models": {"logical": {"name": "engine-model", "revision": "r", "runtime": "v"}},
                "replicas": [
                    {"name": "e1", "url": f"http://127.0.0.1:{engine_port}/v1", "model": "logical"}
                ],
                "monitor": {
                    "interval_seconds": 0.05,
                    "absent_seconds": 0.05,
                    "load_source": "server_load",
                },
                **changes,
            }
            path.write_text(json.dumps(raw))
            stamp = path.stat().st_mtime_ns + 1_000_000
            os.utime(path, ns=(stamp, stamp))

        write()
        gateway = asyncio.create_task(serve(load_config(path), path, reload_seconds=0.05))
        headers = {"authorization": f"Bearer {key}"}
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:

                async def status():
                    try:
                        return (await client.get("/status", headers=headers)).json()
                    except httpx.ConnectError:
                        return {"replicas": {}}

                async def until(condition):
                    for _ in range(200):
                        if condition(await status()):
                            return
                        await asyncio.sleep(0.05)
                    raise AssertionError("configuration edit was not applied")

                await until(lambda s: s["replicas"].get("e1", {}).get("state") == "ready")
                body = {"model": "logical", "messages": [{"role": "user", "content": "x" * 2000}]}
                assert (
                    await client.post("/v1/chat/completions", headers=headers, json=body)
                ).status_code == 200

                # Add a second name for the same engine and shrink the body limit.
                write(
                    replicas=[
                        {"name": n, "url": f"http://127.0.0.1:{engine_port}/v1", "model": "logical"}
                        for n in ("e1", "e2")
                    ],
                    limits={"max_body_bytes": 1000},
                )
                await until(lambda s: s["replicas"].get("e2", {}).get("state") == "ready")
                response = await client.post("/v1/chat/completions", headers=headers, json=body)
                assert response.status_code == 400

                # An invalid edit is ignored; the running configuration stays in force.
                path.write_text("{not json")
                stamp = path.stat().st_mtime_ns + 1_000_000
                os.utime(path, ns=(stamp, stamp))
                await asyncio.sleep(0.3)
                assert set((await status())["replicas"]) == {"e1", "e2"}

                # Removing a replica drains it out of every route.
                write()
                await until(lambda s: set(s["replicas"]) == {"e1"})
                assert (
                    await client.post("/v1/chat/completions", headers=headers, json=body)
                ).status_code == 200
        finally:
            gateway.cancel()
            await asyncio.gather(gateway, return_exceptions=True)
            engine_server.should_exit = True
            await engine_task

    run(check())


def test_new_gateway_process_takes_over_the_port_while_the_old_one_drains(socket_dir):
    tmp_path = socket_dir

    async def check():
        release = asyncio.Event()

        async def chat(request):
            async def chunks():
                yield 'data: {"model":"engine-model","choices":[]}\n\n'
                await release.wait()
                yield "data: [DONE]\n\n"

            if (await request.json()).get("stream"):
                return StreamingResponse(chunks(), media_type="text/event-stream")
            return JSONResponse({"model": "engine-model", "choices": []})

        engine = Starlette(
            routes=[
                Route("/v1/models", lambda r: JSONResponse({"data": [{"id": "engine-model"}]})),
                Route("/v1/chat/completions", chat, methods=["POST"]),
                Route("/metrics", lambda r: PlainTextResponse(METRICS)),
            ]
        )
        engine_port = free_port()
        engine_server = uvicorn.Server(
            uvicorn.Config(engine, port=engine_port, log_level="warning", lifespan="off")
        )
        engine_task = asyncio.create_task(engine_server.serve())
        port = free_port()
        key = add_key(tmp_path / "keys.json", "alice")
        config = tmp_path / "gateway.json"
        config.write_text(
            json.dumps(
                {
                    "port": port,
                    "credentials": "keys.json",
                    "shutdown_seconds": 30,
                    "tenant": {"max_active": 100, "max_queued": 100},
                    "models": {
                        "logical": {"name": "engine-model", "revision": "r", "runtime": "v"}
                    },
                    "replicas": [
                        {
                            "name": "e1",
                            "url": f"http://127.0.0.1:{engine_port}/v1",
                            "model": "logical",
                            "capacity": 8,
                        }
                    ],
                    "monitor": {"interval_seconds": 0.05},
                }
            )
        )

        def start(name):
            log = open(tmp_path / f"{name}.log", "w")
            command = [sys.executable, "-m", "alphacore_serving", "serve", "--config", str(config)]
            return subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)

        async def accepting(name, process):
            for _ in range(400):
                if "accepting on" in (tmp_path / f"{name}.log").read_text():
                    return
                assert process.poll() is None, (tmp_path / f"{name}.log").read_text()
                await asyncio.sleep(0.05)
            raise AssertionError(f"gateway {name} never accepted")

        headers = {"authorization": f"Bearer {key}"}
        body = {"model": "logical", "messages": []}

        async def ask(stream=False):
            # A fresh connection each time, so the kernel picks a listening process.
            url = f"http://127.0.0.1:{port}"
            async with httpx.AsyncClient(base_url=url, timeout=None) as client:
                response = await client.post(
                    "/v1/chat/completions", headers=headers, json={**body, "stream": stream}
                )
                return response.status_code, response.text

        old = start("old")
        new = None
        try:
            await accepting("old", old)
            assert (await ask())[0] == 200
            open_stream = asyncio.create_task(ask(stream=True))
            await asyncio.sleep(0.3)
            new = start("new")
            await accepting("new", new)
            for _ in range(20):
                assert (await ask())[0] == 200
                await asyncio.sleep(0.05)
            assert "took over" in (tmp_path / "old.log").read_text()
            assert not open_stream.done() and old.poll() is None
            release.set()
            status, text = await open_stream
            assert status == 200 and "[DONE]" in text
            for _ in range(100):
                if old.poll() is not None:
                    break
                await asyncio.sleep(0.05)
            assert old.returncode == 0, (tmp_path / "old.log").read_text()
            assert "Cancel" not in (tmp_path / "old.log").read_text()
            assert (await ask())[0] == 200
        finally:
            for process in (old, new):
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait()
            engine_server.should_exit = True
            await engine_task

    run(check())


def test_draining_replica_finishes_open_stream_while_new_requests_move(socket_dir):
    tmp_path = socket_dir

    async def check():
        release = asyncio.Event()
        served = []

        def engine_app(name):
            async def chat(request):
                served.append(name)

                async def chunks():
                    yield 'data: {"model":"engine-model","choices":[]}\n\n'
                    await release.wait()
                    yield "data: [DONE]\n\n"

                if (await request.json()).get("stream"):
                    return StreamingResponse(chunks(), media_type="text/event-stream")
                return JSONResponse({"model": "engine-model", "choices": []})

            return Starlette(
                routes=[
                    Route("/v1/models", lambda r: JSONResponse({"data": [{"id": "engine-model"}]})),
                    Route("/v1/chat/completions", chat, methods=["POST"]),
                    Route("/metrics", lambda r: PlainTextResponse(METRICS)),
                ]
            )

        engines, ports = [], {}
        for name in ("e1", "e2"):
            ports[name] = free_port()
            server = uvicorn.Server(
                uvicorn.Config(
                    engine_app(name), port=ports[name], log_level="warning", lifespan="off"
                )
            )
            engines.append((server, asyncio.create_task(server.serve())))
        port = free_port()
        key = add_key(tmp_path / "keys.json", "alice")
        config = tmp_path / "gateway.json"

        def write(draining):
            replicas = [
                {
                    "name": name,
                    "url": f"http://127.0.0.1:{ports[name]}/v1",
                    "model": "logical",
                    "capacity": 8,
                    **({"draining": True} if name in draining else {}),
                }
                for name in ("e1", "e2")
            ]
            config.write_text(
                json.dumps(
                    {
                        "port": port,
                        "credentials": "keys.json",
                        "tenant": {"max_active": 100, "max_queued": 100},
                        "models": {
                            "logical": {"name": "engine-model", "revision": "r", "runtime": "v"}
                        },
                        "replicas": replicas,
                        "monitor": {"interval_seconds": 0.05},
                    }
                )
            )

        write(draining=["e2"])
        gateway = asyncio.create_task(serve(load_config(config), config, reload_seconds=0.05))
        headers = {"authorization": f"Bearer {key}", "x-conversation-id": "c"}
        body = {"model": "logical", "messages": []}
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=None) as c:
                for _ in range(200):
                    try:
                        status = (await c.get("/status", headers=headers)).json()
                    except httpx.ConnectError:
                        status = {"replicas": {}}
                    if status["replicas"].get("e1", {}).get("state") == "ready":
                        break
                    await asyncio.sleep(0.05)
                assert "e2" not in status["replicas"]

                async def stream():
                    response = await c.post(
                        "/v1/chat/completions", headers=headers, json={**body, "stream": True}
                    )
                    return response.text

                open_stream = asyncio.create_task(stream())
                while served != ["e1"]:
                    await asyncio.sleep(0.01)
                write(draining=["e1"])
                for _ in range(200):
                    status = (await c.get("/status", headers=headers)).json()
                    if status["replicas"].get("e1", {}).get("state") == "draining":
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise AssertionError("e1 never drained")
                for _ in range(200):
                    status = (await c.get("/status", headers=headers)).json()
                    if status["replicas"].get("e2", {}).get("state") == "ready":
                        break
                    await asyncio.sleep(0.05)
                # The same conversation now goes to e2; e1 keeps its open stream.
                await c.post("/v1/chat/completions", headers=headers, json=body)
                assert served[-1] == "e2" and not open_stream.done()
                release.set()
                assert "[DONE]" in await open_stream
                for _ in range(200):
                    status = (await c.get("/status", headers=headers)).json()
                    if "e1" not in status["replicas"]:
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise AssertionError("e1 stayed after its stream ended")
        finally:
            gateway.cancel()
            await asyncio.gather(gateway, return_exceptions=True)
            for server, task in engines:
                server.should_exit = True
                await task

    run(check())


def test_status_lists_every_tenant_only_for_administrators():
    async def check():
        pool = Pool({"alice": Tenant(), "bob": Tenant()})
        credentials = {"key-a": "alice", "key-b": "bob"}
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: None)) as upstream:
            app = create_app(
                pool, {"logical": MODEL}, credentials, upstream, admin_tenants={"alice"}
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:

                async def status(key):
                    response = await client.get(
                        "/status", headers={"authorization": f"Bearer {key}"}
                    )
                    return response.json()

                admin = await status("key-a")
                assert set(admin["tenants"]) == {"alice", "bob"}
                assert admin["tenants"]["bob"] == {"active": 0, "queued": 0}
                assert "tenants" not in await status("key-b")
                app.state.admin_tenants = frozenset({"bob"})  # As a configuration reload does.
                assert "tenants" not in await status("key-a")
                assert set((await status("key-b"))["tenants"]) == {"alice", "bob"}

    run(check())
