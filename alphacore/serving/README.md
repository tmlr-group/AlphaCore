# Optional shared serving

`alphacore-serving` supplies a stable OpenAI-compatible endpoint, bounded
admission and explicit replica lifecycle for an operator-managed deployment.
It is an independent package: installing or importing base `alphacore` does not
install the HTTP server, a model engine, Ray, or a GPU dependency. Existing local
Mac generation clients remain usable without this package.

This is an experimental, single-controller implementation. The earlier NVIDIA
static-pool measurements apply to their recorded configuration.

## Install and compose

```sh
python -m pip install ./alphacore/serving
python -m pytest -q alphacore/serving/tests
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
    pool,
    {"research-model": identity},
    {os.environ["SERVING_TOKEN"]: "research"},
    client,
    limits=GatewayLimits(request_seconds=120, connect_retries=1),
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

`POST /tokenize` and `POST /detokenize` (same authentication and logical model
names) relay to the engine's routes of the same name on the least-loaded ready
replica. They run outside the engine's batch, so they take no tenant slot and
never queue.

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
- Routing selects a ready, identity-compatible replica with the smallest
  `(active + external_load) / capacity`; `external_load` stays zero unless a
  monitor publishes engine-reported load. An `affinity` key passed to
  `Pool.acquire` prefers a stable replica (see the service section). One lease
  covers the complete response/stream; live streams never move. `capacity` is an
  admission cap and load weight, not the engine's sequence count or TP size.
- The fixed request deadline includes body reading, queueing, connection retries
  and stream consumption. The body limit is checked as bytes arrive. Queue/full
  or deadline failures return 503; upstream failures return 502. An interrupted
  stream ends with an in-band `data: {"error": ...}` event (OpenAI-compatible SDKs raise
  on it) rather than inventing a successful completion.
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

Use one authoritative controller in one ASGI worker. There is no distributed
coordinator, token quota/priority policy, cache-location-aware routing,
load-driven autoscaling or scale-down, multi-host allocator, live TP resizing or
MoE elastic-EP support. Do not deploy multiple workers against the same registry.
Health eviction, session affinity and idle-GPU replica launch are available
through the service below.

## Run a shared pool as a service

`python -m alphacore_serving serve --config gateway.json` runs the gateway with an
`EndpointMonitor` over operator-managed vLLM engines. Several gateways (for
example, one per host, each serving its local clients) may share the same
engines; each gateway keeps its own registry and needs no coordination.

```json
{
  "host": "127.0.0.1",
  "port": 19400,
  "credentials": "keys.json",
  "upstream_key": "upstream.key",
  "models": {"qwen3.8-27b-fp8": {"name": "qwen3.8-27b-fp8", "revision": "<weights revision>", "runtime": "vllm-0.23.0"}},
  "replicas": [
    {"name": "node-a-gpu0", "url": "http://127.0.0.1:19401/v1", "model": "qwen3.8-27b-fp8", "capacity": 256},
    {"name": "node-b-gpu01", "url": "http://127.0.0.1:19411/v1", "model": "qwen3.8-27b-fp8", "capacity": 256}
  ],
  "tenant": {"max_active": 1024, "max_queued": 1024},
  "pool": {"max_queued": 4096, "affinity_slack": 8},
  "limits": {"request_seconds": 7200, "max_body_bytes": 67108864, "connect_retries": 4},
  "monitor": {"interval_seconds": 0.25, "failure_threshold": 8, "load_source": "server_load"}
}
```

- `credentials` and `upstream_key` are paths relative to the configuration and
  must be mode 0600. `python -m alphacore_serving add-key --credentials keys.json
  --tenant NAME` appends a random key ending in `-NAME` and prints it once. The gateway checks the
  file every five seconds and applies additions and removals in place, including
  new tenants; an invalid file is reported and the previous keys stay active. Every key holder receives the same `tenant` limits, so the limits are
  memory protection rather than per-user quotas. The upstream key is sent to every
  engine; start vLLM with the same value in `VLLM_API_KEY` so other local users
  cannot bypass the gateway.
- `serve` checks the configuration file every five seconds and applies an edit in
  place. Model identities, limits, tenant and pool settings, monitor and scaler
  settings, credentials and the upstream key take effect for new requests and the
  next monitor or scaler round. A new replica entry joins after its readiness
  check; a removed one stops receiving requests at once and leaves after its live
  streams finish; a capacity change applies in place; a changed URL or model
  identity rejoins the replica through readiness. `"admin_tenants": ["name", ...]`
  lets those tenants' `/status` also list every tenant's running and queued
  requests under `tenants`; everyone else sees only their own. `"draining": true` on a replica
  entry stops new requests to it (conversations move to other replicas) and keeps
  its open requests running; stop the engine once its load reaches zero, then drop
  the flag. In place of `true`, an operator note `{"reason": "...", "by": "...",
  "since": "<ISO time>"}` also drains the replica and is shown by `/pool/status`. The scaler still treats the slot as occupied. The listen address and the
  credentials path apply to the next gateway process. An invalid file is reported
  and the running configuration stays in force.
- A gateway is replaced, for example after an upgrade, by starting a second `serve`
  with the same configuration file while the first runs. The new process takes the
  listening socket over a private Unix socket next to the configuration
  (`.gateway-PORT.handoff`), probes every replica, logs `accepting on`, and then the
  old process stops accepting, finishes its open requests for up to
  `shutdown_seconds` (default 30), and exits with status 0. Both processes accept
  from one socket, so no connection is refused or lost during the handover. Run each
  generation as its own service instance (for example a templated systemd unit with
  `Restart=on-failure`) so the old one is not restarted after it exits.
- The monitor reads each engine's load every interval: running plus waiting
  requests from `/metrics` (`load_source: "metrics"`, about 50 KiB per probe), or
  vLLM's `/load` (`"server_load"`, a few bytes) when every engine runs with
  `--enable-server-load-tracking`; without that flag `/load` always reports zero.
  Also pass `--disable-uvicorn-access-log`: several gateways probing every 0.25 s
  otherwise add about a dozen access-log lines per second to each engine log.
  That load minus this gateway's own leases becomes the replica's `external_load`;
  routing minimizes `(active + external_load) / capacity`, breaking ties at random,
  so gateways that share engines see each other's load within one interval and
  simultaneous bursts from several gateways do not converge on one replica.
- After `failure_threshold` consecutive failed probes a replica is drained at
  once and removed when its leases end. When the engine answers again it rejoins
  through the full model-list and warm-up readiness check. Engines are
  `ExternalEndpoint`s: the service never starts or stops them.
- Requests carrying `X-Conversation-ID` prefer one replica chosen by rendezvous
  hashing of tenant and header value. Every gateway computes the same order, so a
  conversation reaches the same engine prefix cache from any host; removing a
  replica moves only the conversations it held. The preferred replica is skipped
  while it carries more than `affinity_slack` requests above the least-loaded
  candidate. This is routing affinity; it does not query or guarantee cache
  residency.
- An optional `autoscale` section starts replicas on local GPUs that stay idle:
  `{"slots": [...], "launch": ["/path/launch-replica.sh", "{name}", "{port}", "{gpus}"],
  "gpus_per_replica": 2, "idle_seconds": 1800, "idle_memory_mib": 1024,
  "exclude_gpus": [7], "gpu_domains": [[0, 1, 2, 3], [4, 5, 6, 7]]}`. Excluded GPUs
  are never claimed. A GPU is idle when `nvidia-smi` shows no compute process on it
  and less memory in use than the threshold. Memory in use is the largest of
  `memory.used` and the framebuffer and BAR1 "Used" figures of `nvidia-smi -q -d
  MEMORY`: memory the driver still holds after its process exited can be missing from
  `memory.used` but is still counted under BAR1, and CUDA cannot allocate it. Once
  `gpus_per_replica` GPUs stay idle for the whole window, the command runs for the
  first slot whose port is closed. Set `"gpu_memory_utilization"` to the fraction of
  each GPU the launched engine claims at startup (vLLM's `--gpu-memory-utilization`)
  and an idle GPU joins a group only if that much of its usable memory (total minus
  the driver's reserve) is free; a GPU short of it is logged once and starts its idle
  window when the memory is back, while other idle GPUs group without it. This check
  uses the same `nvidia-smi` figures as the idle threshold, not CUDA's free memory, so
  it only takes effect when `idle_memory_mib` exceeds (1 - fraction) x usable memory;
  counting driver-held memory (above) is what keeps such GPUs from looking idle. If
  `nvidia-smi -q -d MEMORY` fails, `/pool/status` falls back to `memory.used` (with a
  warning at most every 10 minutes) while the scaler skips that scan. Any idle
  GPUs may form a group: groups inside one `gpu_domains` entry (for example the GPUs
  behind one PCIe switch) are formed first, then leftover GPUs pair across domains. Slots are ordinary
  `replicas` entries, so every gateway that lists them joins the new engine through
  the monitor. The command must start a detached service (for example `systemd-run
  --user --collect`) and return; `{gpu_uuids}` is also available. A launch resets the
  group's idle window, and a slot is not reused within `startup_grace_seconds`. The
  scaler never stops an engine: releasing GPUs is an operator action.
- An optional `status` section serves an unauthenticated `GET /pool/status`, so
  every local user can see the pool without a key:
  `{"name": "node-b", "hosts": [{"name": "node-a", "url": "http://127.0.0.1:19490"},
  {"name": "node-b"}]}`. `hosts` lists every gateway in display order; the entry
  without `url` is this one. The gateway samples its own GPUs with `nvidia-smi` every
  `interval_seconds` (default 2) and reports, per GPU, utilization now and averaged
  over `window_seconds` (default 10), memory, and each compute process's Linux user.
  A process belongs to a replica when it or an ancestor was started with `--port N`
  for a configured replica port, as `vllm serve` and its workers are. Each local
  replica also reports running and waiting requests from its `/metrics`, and the
  gateway reports its own tenants' in-flight and queued requests. `?scope=local`
  returns only this host; otherwise the gateway adds each peer's local report
  (fetched within `peer_seconds`, default 3, without the upstream key) and keeps an
  unreachable peer's last report with its age. Reserved GPUs (`exclude_gpus`) carry
  the note from `"reservations": {"7": {"reason": "...", "by": "...", "since": "..."}}`,
  and idle GPUs show when the scaler may claim them. Each tenant's generation
  requests and failures over the last day are reported under `usage`; set
  `usage_dir` so gateway processes keep these counts across a handover. The report names tenants and
  GPU users, so keep the gateway on loopback or a trusted address. `qpool` (installed
  with the package, or `alphacore_serving/qpool.py` run alone with Python 3.10+ and
  no dependencies) prints it as tables: `qpool`, `qpool pool`, `qpool gpu [HOST]`,
  `--watch [SECONDS]`, `--json`, and `qpool help [COMMAND]` for a guide with examples; `?format=text[&section=pool|gpu&host=NAME]` returns
  the same text for `curl`. A peer gateway on another host is reached through the
  same kind of tunnel as its engines.
- An optional `actions` section lets local users ask the pool for GPUs on their host
  without a key: `{"socket": "/shared/run/qpool.sock", "command":
  ["/path/pool-tool", "_user"], "default_minutes": 10, "max_minutes": 30,
  "max_gpus": 8, "timeout_seconds": 120}`. The gateway listens on that Unix socket
  (mode 0666, so its directory must be searchable by every user), learns each
  caller's login from the kernel (`SO_PEERCRED` on Linux, `getpeereid` on macOS),
  checks the message, and runs
  `command + [action, user]` with the message as JSON on stdin, one action at a time.
  The operator's command decides what to grant, performs it and prints a JSON answer
  (`{"ok": ..., "lines": [...]}`) that `qpool request N --reason R [--min M]`,
  `qpool mine` and `qpool release [GPU ...]` print. The command records grants as
  `"holds": {"6": {"user": "...", "reason": "...", "until": "<ISO time>"}}`; a hold
  without `until` lasts until the command sets one. The scaler treats a held GPU as
  busy, so its idle window starts only when the hold ends, and `/pool/status` shows
  each hold with its user, reason and remaining time. [qpool](../../docs/qpool.md)
  explains the commands to users and the command contract to operators.
- The service sets glibc's mmap threshold to 1 MiB at startup. Without it, glibc
  raises the threshold after the first large free and keeps freed multi-megabyte
  body buffers resident. In a 15-minute run with 12 long streams plus four clients
  posting 3,567 base64 bodies of 4–64 MiB, RSS stayed between 156 and 721 MiB with
  no upward trend and was 279 MiB after the load stopped. Bodies are parsed on the
  event-loop thread, so there are no per-thread malloc arenas to multiply this.
- A refused connection is never dispatched, so it is retried on another replica up to
  `connect_retries` times. The service also drains the refused replica immediately
  (`drain_on_connect_error`, default off for library use without a monitor); the
  monitor removes it and rejoins it once it answers again.
- Each request logs one line with operation, tenant, replica, status and duration;
  streams log when they finish or are interrupted. Payloads are never logged.
- `GET /status` (authenticated) reports replica state, local leases and external
  load plus the caller's own tenant counters; it omits engine URLs. Non-200 engine
  responses relay the engine's JSON error body, such as a context-length error.

Reaching engines on other hosts is a deployment concern. A tested layout gives
every replica a port number unique across hosts and has each host open one
`ssh -N -L 127.0.0.1:PORT:127.0.0.1:PORT` tunnel per peer, so all replicas appear
on every host's loopback and all gateways share one configuration. Use a
dedicated tunnel key restricted in the peer's `authorized_keys` with
`restrict,port-forwarding,command="/bin/false",permitopen="127.0.0.1:PORT"`, and
run engines, tunnels and the gateway as `systemd --user` units with restart
policies. A tunnel whose peer engine is down still accepts connections, so such
requests fail with 502 until the monitor evicts the replica.

## Durable controller recovery on a local POSIX host

Opt into `Controller(pool, client, journal=absolute_private_directory)` and
`persistent.SupervisedProcessResource` for controller restart recovery. Base Core
and an ordinary in-memory serving controller remain independent of this mode.
The journal uses an exclusive controller lock; a second controller cannot share
it. Resource intent is fsynced before allocation, and readiness is persisted before
admission. The journal requires an initially empty pool and owned mode-0700
directories, with bounded, owner-only regular receipt files.

```python
from pathlib import Path
from uuid import uuid4
from alphacore_serving.persistent import SupervisedProcessResource

controller = Controller(pool, client, journal=Path("/absolute/private/serving-state"))
await controller.recover()  # Reclaim interrupted allocations before accepting work.
allocation = SupervisedProcessResource(
    controller.journal.resources / uuid4().hex,
    ["/absolute/engine-python", "-m", "engine.server", "--port", "8101"],
    log_path=Path("/absolute/private/engine-unique.log"),
    stop_seconds=10,
)
await controller.join(Replica("replica-1", "http://127.0.0.1:8101/v1", identity), allocation)
# At orderly shutdown:
await controller.reconcile(desired=set())
controller.close()
```

Each allocation starts a separate supervisor that retains the engine's unreaped
group leader through cleanup, including when the original controller is killed.
Recovery writes durable stop intent and waits for the supervisor's release
receipt and ownership lock. It never signals a recorded PID, adopts a process
name, or assumes a disappeared controller stopped its engines. Intent and lock
ordering also prevents a late supervisor from launching after cancellation.
Engine children must remain in the allocated process group; engines that detach
or invoke external service managers are outside this local trusted profile.

Recovery conservatively stops old allocations. Interrupted client streams fail;
they are not replayed, resumed, or counted as successful. An explicit fresh join
must perform loading and readiness again. This is resource recovery, not
transparent request failover. Ordinary draining still preserves live streams and
retains receipts on timeout or failed release. Final resource receipts and logs
remain available after registry removal.

If the supervisor itself is killed or loses its ownership lock while its engine
may exist, recovery fails closed and retains the receipt. It cannot safely adopt
the abandoned numeric process group. This requires operator reconciliation; do
not delete the journal or signal a recorded PID without independent ownership
proof. A verified different host boot allows obsolete allocations to be retired.
Persistent journals cannot wrap externally owned endpoints or arbitrary resource
implementations. The in-memory `ExternalEndpoint` path remains available and
never claims ownership of another service.

## Mac witness and qualification boundary

The [live witness](scripts/check_live_gateway.py) runs a real loopback HTTP
gateway against an existing engine, authenticates two tenants, sends four
streamed requests capped at eight output tokens, and verifies the same client
endpoint after drain/removal/readiness rejoin. Readiness adds two one-token
warm-ups. It never stops the external engine. The default `llama-cpp` request
profile retains `chat_template_kwargs.enable_thinking=false`. Example:

```sh
python alphacore/serving/scripts/check_live_gateway.py \
  --endpoint http://127.0.0.1:18952/v1 --model qwen3.8-27b-fp8 \
  --revision c3a462cc3d38cf351f3b26cbd763469eeb74ef81 \
  --runtime omlx-0.7.4.dev1 --output live-gateway.json
```

For an existing Ollama endpoint advertising `qwen3.8:27b`, select its explicit
request profile (the model, revision and runtime describe your actual service):

```sh
python alphacore/serving/scripts/check_live_gateway.py \
  --endpoint http://127.0.0.1:18461/v1 --model qwen3.8:27b \
  --revision YOUR_VERIFIED_MODEL_DIGEST --runtime YOUR_OLLAMA_VERSION \
  --provider-profile ollama --output live-gateway-ollama.json
```

This sends `reasoning_effort=none`. `--request-fields '{"max_tokens":16}'`
can override sampling/vendor fields explicitly; `max_tokens` is bounded to
1–128. Model, messages and streaming protocol fields remain owned by the
witness. Each request reports separate `sse_terminated`, `visible_text` and
`token_usage` checks, actual text and usage; diagnostics are saved even when
one check fails. The successful receipt includes two tenants before and after
drain/rejoin and the final empty pool. A reasoning-only response can have valid
SSE and usage while failing the visible-text check.

Unix sockets use encoded-byte limits (103 bytes on macOS, 107 on Linux).
Configured action paths and the handoff path next to the gateway configuration
are checked before binding. Use a private short directory under `/tmp` when the
normal macOS temporary path is too long. The test suite allocates private short
socket fixtures, so its normal `python -m pytest -q -ra tests` command supports
the system default `TMPDIR`; a global `--basetemp` override is unnecessary.

Recorded local macOS live-gateway witness checks distinguish real model
execution from constructed lifecycle tests. Formal
fixed-workload throughput, P95 TTFT/TPOT, queue/deadline failure rates, token
fairness, KV/preemption and startup/drain/resource comparisons belong to Diana.
Four tiny requests to one engine are not that comparison, physical replica
scaling evidence or an autoscaling qualification. Linux and NVIDIA tests were
explicitly excluded from this task; historical #19 remains tied to its host.

## Non-reaping process observation

Serving owns its asynchronous `ProcessResource` allocate/release/supervisor
lifecycle and ships its exit observer with the standalone serving wheel. Core
exposes `ChildExitObserver` for its foundation callers. The serving implementation
retains this small platform mechanism so the current serving distribution can
install with its declared HTTP/process dependencies. Sharing the Core observer
requires a versioned foundation dependency that guarantees that API.

Changes to this mechanism require Linux and macOS exit, cancellation, release
retry and leader/descendant cleanup checks. The synchronous Core process-group
runner and asynchronous Serving resource have distinct lifecycle contracts.
