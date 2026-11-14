# Optional shared serving

`alphacore-serving` supplies a stable OpenAI-compatible endpoint, bounded
admission and explicit replica lifecycle for an operator-managed deployment.
It is an independent package: installing or importing base `alphacore` does not
install the HTTP server, a model engine, Ray, or a GPU dependency. Existing local
Mac generation clients remain usable without this package.

This is an experimental, single-controller implementation for issue
[#40](https://github.com/tmlr-group/AlphaCore/issues/40). It does not yet
qualify the entire shared-serving product or supersede the NVIDIA static-pool
measurements in [#19](https://github.com/tmlr-group/AlphaCore/issues/19).

## Install and compose

```sh
python -m pip install ./packages/serving
python -m pytest -q packages/serving/tests
```

Construct `Pool`, `Controller` and the ASGI app in the same event loop. The
operator owns credentials, model identities, replica URLs, allocation commands
and TLS. The application supplies its own prompts, sampling parameters, output
budgets and chosen logical model; the gateway forwards these to the engine.
Intra-engine batching, KV management and prefill/decode scheduling stay upstream.

```python
import os
import httpx
from alphacore_serving.control import Controller, ExternalEndpoint
from alphacore_serving.gateway import GatewayLimits, create_app
from alphacore_serving.pool import ModelIdentity, Pool, Replica, Tenant

# Inside an application's async lifespan; keep client/controller alive until drain.
identity = ModelIdentity("engine-model-id", "verified-weight-revision", "runtime-pin")
pool = Pool({"research": Tenant(max_active=2, max_queued=8)}, max_queued=32)
client = httpx.AsyncClient(timeout=120, trust_env=False)
controller = Controller(pool, client)
await controller.join(
    Replica("local-1", "http://127.0.0.1:8000/v1", identity, capacity=2),
    ExternalEndpoint(),
    timeout=120,
)
app = create_app(
    pool, {"research-model": identity}, {os.environ["SERVING_TOKEN"]: "research"},
    client, limits=GatewayLimits(request_seconds=120, connect_retries=1),
)
# Serve app using one ASGI worker. During orderly shutdown:
await controller.reconcile(desired=set(), timeout=120)
await client.aclose()
```

`GET /v1/models`, `POST /v1/chat/completions` and `POST /v1/completions`
require `Authorization: Bearer ...`. Only configured logical model names route.
The bearer key selects the tenant; a caller cannot select another tenant using
an arbitrary request field. Multiple keys may belong to the same tenant.
Responses use the requested logical model name. Streaming responses also carry
`X-AlphaCore-Replica` and the operator-declared `X-AlphaCore-Model-Revision`.

The HTTP engine must provide an OpenAI-style model list and chat completion for
readiness. A model-list response alone does not admit a replica: a one-token
warm-up must complete and report the expected model name. Runtime and weight
revision are **operator declarations**, not cryptographic remote attestation.
The operator must verify those artifacts before registration and keep the
endpoint's model binding unchanged. Different identities never share a route.

## Admission and lifetime

- Each tenant has a FIFO queue and active-request cap; a global queue cap bounds
  waiting work. Backlogged tenants receive turns in round-robin order. This is
  request fairness, not a token-weighted or latency fairness guarantee.
- Routing selects a ready, identity-compatible replica with the smallest active
  fraction. One lease covers the complete response/stream; live streams never
  move. `capacity` is an admission cap, not the engine's sequence count or TP size.
- The fixed request deadline includes body reading, queueing, connection retries
  and stream consumption. The body limit is checked as bytes arrive. Queue/full
  or deadline failures return 503; upstream failures return 502. An interrupted
  stream terminates rather than inventing a successful completion.
- Only connection failures before dispatch may retry, bounded by
  `connect_retries` and the original deadline. An already-dispatched read/write
  failure, upstream status or partial stream never retries. Another replica must
  match the same identity. Application-level retries remain application policy.
- Client disconnect/cancellation releases a queued reservation or active lease
  and closes the upstream response. Engines remain responsible for honoring the
  closed upstream connection as cancellation; this cannot forcibly preempt a
  noncooperating remote engine.
- Drain stops new leases immediately. Removal waits for existing leases, releases
  owned resources and then removes registry state. A drain timeout preserves the
  stream and ownership for a later retry. Release failures retain draining state;
  `reconcile(desired=...)` retries removal without adopting unknown resources.

`ExternalEndpoint` never starts/stops an externally owned service.
`backends.ProcessResource` optionally allocates a POSIX engine from explicit argv
(without a shell), an exclusive log file and optional environment/working
directory. Release sends TERM to the group and allows the leader up to the
configured grace period to exit. It sends KILL to the still-owned group before
reaping the leader. A cancelled caller may await release again. The resource is
the sole child reaper and requires the default SIGCHLD disposition. Engine packages
and model files are independently installed by the operator. No remote/resource
manager provisioner is implied.

Use one authoritative controller in one ASGI worker. There is no persistent
restart/adoption journal, distributed coordinator, token quota/priority policy,
automatic health eviction, prefix-cache routing, autoscaler, multi-host
allocator, live TP resizing or MoE elastic-EP support. Do not deploy multiple
workers against this in-memory registry or describe reconciliation as crash
recovery. Automatic scaling and restart recovery remain separate acceptance work.

## Mac witness and qualification boundary

The [live witness](scripts/check_live_gateway.py) runs a real loopback HTTP
gateway against an existing engine, authenticates two tenants, sends four
streamed requests capped at eight output tokens, and verifies the same client
endpoint after drain/removal/readiness rejoin. Readiness adds two one-token
warm-ups. It never stops the external engine. Example:

```sh
python packages/serving/scripts/check_live_gateway.py \
  --endpoint http://127.0.0.1:18952/v1 --model qwen3.8-27b-fp8 \
  --revision c3a462cc3d38cf351f3b26cbd763469eeb74ef81 \
  --runtime omlx-0.7.4.dev1 --output live-gateway.json
```

[Recorded Mac validation](../../docs/refactor/shared-serving-mac-20261114.md)
distinguishes real model execution from constructed lifecycle tests. Formal
fixed-workload throughput, P95 TTFT/TPOT, queue/deadline failure rates, token
fairness, KV/preemption and startup/drain/resource comparisons belong to Diana.
Four tiny requests to one engine are not that comparison, physical replica
scaling evidence or an autoscaling qualification. Linux and NVIDIA tests were
explicitly excluded from this task; historical #19 remains tied to its host.
