# Managed generation dispatch

`alphacore.generation.dispatch.GenerationDispatcher` binds one raw backend to an
explicit, borrowed `ResourceOwner`. Pass `dispatcher.backend` to consumers. Its
`generate`, `generate_batch`, `agenerate`, `agenerate_batch` and `submit` paths
all enter that same owner once; the dispatcher calls the raw backend's public
single-request validation path, not private transport methods.

The change is opt-in. Existing raw backend calls, configuration defaults and
their batch contracts are unchanged. Do not retain a second consumer reference
to the raw backend after binding it. Binding an already managed facade is refused.

## Supported adapters

| Backend | Managed execution | Requirements |
| --- | --- | --- |
| OpenAI-compatible | Persistent bounded thread workers, public `generate(request)` | `max_retries=0`, no legacy local profile; a client suitable for concurrent use when concurrency exceeds one |
| verl LLM server | Persistent owner loop, public `agenerate_batch([request])` | Injected async client must be usable on that owner loop; native tokens and provenance remain unchanged |
| Explicit local backend | Public sync/async entry selected by `GenerationDispatchCapabilities` | Declare `remote=False` only when completion of the local operation proves all of its work finished |
| Other/legacy backend | Refused before dispatch | No silent fallback to an untracked worker |

Backend capabilities opt into the adapter contract; they do not grant a generic
remote abort operation. Async clients already bound to an unrelated loop cannot
be migrated by the dispatcher. Service-specific startup, shutdown and abort
acknowledgements remain the transport/service owner's responsibility.

The shared resource's limits bound work across all bound instances and batches.
Each binding also holds its own backend slot until the owner records physical
settlement, including after a transport exits with unknown upstream work. Both layers have
bounded admitted work; cancellation actively wakes an async backend-admission
waiter without cancelling an in-flight provider Task. Resource IDs are explicit
composition policy. Matching endpoint URLs never creates implicit sharing.

## Usage

```python
from alphacore.execution.concurrency import ResourceLimits, ResourceOwner
from alphacore.generation import GenerationDispatcher, OpenAICompatibleGenerationBackend

owner = ResourceOwner({"policy": ResourceLimits(max_running=8, max_pending=64)})
raw = OpenAICompatibleGenerationBackend(
    base_url="http://your-model-server/v1",
    max_retries=0,
    max_concurrency=8,
)
dispatcher = GenerationDispatcher(
    raw, owner=owner, resource="policy", owns_backend=True,
)
backend = dispatcher.backend
# backend.generate(request) / await backend.agenerate(request)
# handle = backend.submit(request, control=operation_control)
# await handle.result(); await handle.settlement()
```

This is a configuration fragment requiring a real endpoint and canonical
GenerationRequest inputs. It does not launch a server. `owns_backend=True`
transfers the client/backend lifetime; the resource owner and external service
remain borrowed. Without that flag, the caller retains backend cleanup.

## Ordering, errors and cancellation

- Batch identities and types are checked before any provider dispatch. The
  final result list preserves request order and cardinality; failed batches do
  not return partial success lists.
- Inputs are snapshotted before admission so caller mutation cannot change a
  queued prompt. Unsupported non-copyable provider objects fail before dispatch.
- `OperationControl` supplies parent cancellation and the minimum absolute
  deadline. Queue time consumes that deadline. A legacy backend control is still
  checked; callers needing active queued cancellation must inject the managed
  control, rather than relying only on a transport's legacy stop checks.
- Cancelling a batch wait requests stop only for that batch's handles, not the
  whole shared owner. Direct handle-wait cancellation alone abandons the wait.
- A local HTTP timeout/error can end result waiting while remote work remains
  unknown. The worker exiting or connection closing does not release capacity.
  The operation stays retained, with `GenerationSettlementUnknown` evidence.
- Complete provider responses mark the provider boundary before parsing. A
  malformed but fully received response can therefore fail validation while
  physically settling honestly. A partial stream never proves completion.
- SDK keyword binding happens before dispatch when the client exposes its
  signature. An unsupported keyword can fail locally without spending capacity
  on unknown remote work. An explicit admission rejection such as a context-length
  HTTP 400 settles the attempt. Ambiguous replies such as HTTP 408, 499 and 5xx
  keep the permit until independent completion proof arrives.
- Provider retries are refused for managed OpenAI calls: a later successful
  attempt would not prove that a timed-out earlier attempt had stopped.
- On batch failure, provider work may remain unresolved and owned. Callers must
  inspect settlement/cleanup state; the batch exception is not an abort receipt.
- Original exception objects and attributes are preserved through the managed
  future bridge, including Python versions that otherwise convert TimeoutError.

Each successful response keeps its original token/provenance facts and gains a
`backend_metadata.generation_dispatch` record containing resource ID, effective
limits, mode and operation ID. The facade's `run_identity` carries the stable
binding facts without its per-instance random operation namespace. Updating
weights through the facade is refused until all its accepted operations have
physically settled; training admission and group/version policy remain with Hebe.

## Cleanup and reconciliation

`dispatcher.close(timeout=...)` requests stop for its own scope and returns a
`CloseReport`; `await dispatcher.aclose(...)` is the asynchronous equivalent.
Unresolved operations retain their permits, backend and client. The injected
owner remains available to other callers. When the last acknowledgement arrives,
deferred cleanup closes owned workers/clients exactly once, off the owner loop.
The facade's `close()` raises `GenerationCleanupError` on unresolved or failed
cleanup, preserving the report.

For an observer/transport that failed without a completion acknowledgement, an
authorized operator may call `owner.reconcile(Settlement(...))` with explicit
proof for the retained operation ID. This is not a force-release switch. Do not
infer remote completion from a timeout, local Task cancellation or an idle client.
For a stalled async provider such as verl, first request cancellation or let the
managed deadline expire. If the service owner independently confirms that this
remote operation has stopped, supply that proof through the same API. The
dispatcher then cancels its local transport wait and retains both the backend
slot and the owner's permit until the local task has unwound.
The owner does not kill operator-owned services or replay inference. Source and
unit tests establish this mechanism; actual service abort/settlement protocols
need their own runtime qualification.

The shared owner API additionally exposes resource-limit inspection, blocking
result/settlement waits and nonblocking settlement callbacks. Blocking waits
belong on caller threads; the facade refuses sync generation on the owner loop.
Callback failures are isolated, and callback bodies must not block.

See the [November 16 candidate validation record](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/concurrency-candidate-validation.md)
for exact candidate bases, environment identities, installed consumer checks and
the limits of the constructed provider fixtures.

That historical candidate record retains its original review and delivery
status. Select current deployment evidence through the
[compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md).
