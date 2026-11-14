"""Bounded real-engine witness, not a Diana-owned serving benchmark.

Run against an explicitly operator-owned local OpenAI endpoint. Four measured
requests of at most eight tokens plus two one-token readiness warm-ups. Nothing
stops the external engine. The gateway itself uses an ephemeral loopback port.
"""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import platform
import secrets
import socket
import time
from pathlib import Path

import alphacore_serving
import httpx
import uvicorn
from alphacore_serving.control import Controller, ExternalEndpoint
from alphacore_serving.gateway import GatewayLimits, create_app
from alphacore_serving.pool import ModelIdentity, Pool, Replica, Tenant


async def check(args):
    identity = ModelIdentity(args.model, args.revision, args.runtime)
    pool = Pool({"a": Tenant(), "b": Tenant()})
    key_a, key_b = secrets.token_hex(24), secrets.token_hex(24)
    records = []
    async with httpx.AsyncClient(timeout=120, trust_env=False) as engine:
        controller = Controller(pool, engine)
        started = time.monotonic()
        await controller.join(
            Replica("local", args.endpoint, identity), ExternalEndpoint(), timeout=120
        )
        join_seconds = time.monotonic() - started
        app = create_app(
            pool,
            {"research": identity},
            {key_a: "a", key_b: "b"},
            engine,
            limits=GatewayLimits(request_seconds=120),
        )
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("gateway failed to start")
                await asyncio.sleep(0.01)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", timeout=130, trust_env=False
            ) as client:
                assert (await client.get("/v1/models")).status_code == 401

                async def request(tenant, key, index):
                    began = time.monotonic()
                    first = None
                    chunks = []
                    usage = None
                    done = False
                    async with client.stream(
                        "POST",
                        "/v1/chat/completions",
                        headers={"authorization": f"Bearer {key}"},
                        json={
                            "model": "research",
                            "messages": [{"role": "user", "content": "Reply with the word ready."}],
                            "temperature": 0,
                            "seed": 7,
                            "max_tokens": 8,
                            "chat_template_kwargs": {"enable_thinking": False},
                            "stream": True,
                            "stream_options": {"include_usage": True},
                        },
                    ) as response:
                        response.raise_for_status()
                        assert response.headers["x-alphacore-model-revision"] == args.revision
                        async for line in response.aiter_lines():
                            if line == "data: [DONE]":
                                done = True
                            elif line.startswith("data:"):
                                event = json.loads(line[5:])
                                assert event.get("model", "research") == "research"
                                usage = event.get("usage") or usage
                                for choice in event.get("choices", []):
                                    content = choice.get("delta", {}).get("content", "")
                                    if content:
                                        first = first or time.monotonic()
                                        chunks.append(content)
                    if not done or not chunks or not usage:
                        raise AssertionError(
                            "missing terminal event, generated text or token accounting"
                        )
                    assert 0 < usage["completion_tokens"] <= 8
                    records.append(
                        {
                            "tenant": tenant,
                            "request": index,
                            "ttft_seconds": first - began,
                            "wall_seconds": time.monotonic() - began,
                            "usage": usage,
                            "output_sha256": hashlib.sha256("".join(chunks).encode()).hexdigest(),
                        }
                    )

                await asyncio.gather(request("a", key_a, 0), request("b", key_b, 1))
                drain_started = time.monotonic()
                await controller.remove("local")
                drain_seconds = time.monotonic() - drain_started
                assert not pool.replicas
                # Same client URL after explicit removal and readiness-gated rejoin.
                await controller.join(
                    Replica("local-rejoined", args.endpoint, identity), ExternalEndpoint()
                )
                await asyncio.gather(request("a", key_a, 2), request("b", key_b, 3))
                snapshot = pool.snapshot()
                assert all(
                    not x["active"] and not x["queued"] for x in snapshot["tenants"].values()
                )
                await controller.reconcile(desired=set())
        finally:
            server.should_exit = True
            await task
            sock.close()
            if controller._resources:
                await controller.reconcile(desired=set())
    package = Path(alphacore_serving.__file__).parent
    report = {
        "package": {
            "version": importlib.metadata.version("alphacore-serving"),
            "files": {
                str(path.relative_to(package)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(package.rglob("*.py"))
            },
        },
        "profile": {
            "os": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "model": vars(identity),
        "join_seconds": join_seconds,
        "drain_seconds": drain_seconds,
        "requests": records,
        "final_pool": pool.snapshot(),
        "limitations": [
            "one externally owned engine; no physical replica scaling",
            "revision/runtime are operator declarations",
            "bounded engineering witness, not Diana comparison, autoscaling or capacity evidence",
        ],
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {"completed": len(records), "output": str(args.output), "join_seconds": join_seconds}
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--runtime", required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(check(parser.parse_args()))
