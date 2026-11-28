# Shared execution admission, cancellation and settlement

Core provides process-local resource admission, cancellation and physical
settlement for explicitly composed operations.
It does not enable Apollo workflow branches, independent Native trajectories,
multi-tool turns or Diana episode concurrency by itself. The opt-in
[generation dispatcher](generation-dispatch.md) binds supported model transports
to this owner; existing unbound transport defaults remain unchanged.

## Public interfaces

All three modules below use only the standard library and are available in a
base Core installation.

| Module | Responsibility |
| --- | --- |
| `alphacore.execution.cancellation` | `CancellationToken`, scoped `OperationControl`, cancellation and deadline exceptions |
| `alphacore.execution.concurrency` | `ResourceOwner`, limits, shared/exclusive claims, operation handles, settlement and close reports |
| `alphacore.execution.thread_work` | `ThreadWork`, a local-function adapter using a caller-owned thread pool |

The existing `alphacore.execution.sandbox.base.CancellationToken` symbol refers
to the same canonical token class. Existing `cancel()`, `cancelled` and `wait()`
calls retain their behavior. A new `add_callback()` subscription actively wakes
waiters; cancellation does not depend on a sibling completion event. Callbacks
run outside the token lock, must be nonblocking, and may unsubscribe. Subscriber
exceptions are logged without preventing other cancellation notifications.

`OperationControl(scope_id, deadline=..., parent=...)` inherits parent stop and
the minimum absolute `time.monotonic()` deadline. The deadline property is read
only; child cancellation does not cancel its siblings or parent. Owner-created
children detach their parent subscriptions after completion. Application-created
scopes should call `close()` after their owned operations finish; this only
detaches the scope and does not stop work. Standalone users must call `check()`;
the owner arms timers for submitted operations, including queued operations.

## Admission and ordering

Construct one explicit owner with named `ResourceLimits(max_running,
max_pending)`. Both limits are positive integers. Each accepted ID is unique for
the entire owner lifetime, including after completion. Scope the owner to a run
or composition; its duplicate-ID registry lives until the owner is discarded.

`submit(operation_id=..., resource=..., factory=..., control=..., conflicts=...)`
is thread-safe and returns an `OperationHandle`. It checks configuration,
duplicate identities and queue capacity before starting work. A saturated queue
raises `AdmissionQueueFull`; callers must not hide that rejection behind an
unbounded retry or executor queue. A pre-stopped request gets a stopped result
and a `never started` settlement without invoking its factory.

The factory runs only after capacity and every conflict claim are admitted
atomically. It synchronously returns an `OwnedWork` with async `result()` and
`settlement()` methods and a synchronous, nonblocking `request_cancel(reason)`.
Factories and lifecycle methods execute on the owner's persistent event-loop
thread and must not block it. A blocking local operation belongs in `ThreadWork`.
Loop-bound transport clients must be created/used consistently on that owner
loop. The owner does not cancel its private lifecycle observers when callers
abandon their waits.

Claims are trusted, explicit keys, shared across the resources of this owner:
`ConflictClaim("workspace", "shared")` permits multiple readers;
`ConflictClaim("workspace", "exclusive")` excludes all other holders.
Admission follows FIFO among eligible operations. A blocked older claim cannot
be bypassed by a later conflicting claim, including a reader arriving behind a
writer. Unrelated keys may proceed. No request holds a partial claim while
waiting for the rest. Domains must canonicalize paths and determine conflicts;
different URLs/tool names do not imply isolation.

One owner is process-local; it is not a distributed semaphore. Separate owners
are independent. An inherited owner or handle rejects use in another process
with `OwnerProcessMismatch`, rather than waiting on an event-loop thread that
does not survive fork. Composition must inject the same owner into wrappers sharing
a physical resource. Logical trajectory/role slots are separate from these
physical permits. Transport bindings must acquire each permit once,
across sync, async and batch-facing paths, and release model permits before
waiting for a tool. Existing unbound backends are not automatically gated.

## Results and physical completion are separate

`await handle.result()` returns the logical outcome. Cancelling its caller Task
only abandons that wait; another caller may still retrieve the outcome.
`handle.request_cancel(reason)` signals that operation's child scope and asks
its adapter to stop once. It can fail result waiting immediately, but neither
action releases physical capacity or conflict claims.

`await handle.settlement()` requires `Settlement(operation_id, outcome,
evidence, cleanup_errors=...)`. The ID must match and evidence must be nonempty.
The adapter must attest actual completion/stop and owned-resource cleanup. Core
validates the structure; it cannot independently prove external service state.
A local HTTP timeout, connection closure or Python waiter cancellation is not
remote-stop evidence. Such an adapter must continue observing the remote work
and retain its permit until genuine acknowledgement arrives.

The first published result/error is retained. Stop-hook failures and settlement
cleanup errors are recorded separately in the settlement and close report.
Callers must check both the result and settlement; a successful result alone
does not establish cleanup success. A valid physical settlement can release
capacity while result decoding is still pending, but owner shutdown still waits
for its result observer. Late results never replace a previously published stop
or primary failure.

A failed factory is conservatively treated as unknown: it may have started
external work before raising. A malformed or failed settlement observer also
retains capacity. `snapshot()` exposes running, pending and unknown-observer
IDs. `reconcile(Settlement(...))` requires independent proof from the trusted
owner/operator. A failed observer or factory can be reconciled directly. With
a still-pending observer, only a stopped adapter with a nonblocking
`accept_stop_proof(proof)` hook can accept the proof. The hook runs on the owner
loop and returns whether it accepted the proof. Capacity and claims remain held
until the observer reports completion, including local cleanup. A stop request
or a deadline on its own never supplies this proof.

`close(timeout=1.0)` and `await aclose(timeout=1.0)` reject new work, stop pending
work, request stop for running work, and bound the wait. `CloseReport.closed`
means the owner loop has closed; successful cleanup additionally requires no
`unresolved_operation_ids` and no `cleanup_errors`. A timed-out close retains
unresolved work and permits on the still-live owner loop. The owner can later
finish when acknowledgement arrives, or after explicit reconciliation; closing
again returns the final report. Never discard an unresolved owner or mistake its
daemon thread for a process-exit guarantee. Reconcile remote history before
restarting a run; process-local state is not durable admission.

The owner never shuts down a caller-owned executor, kills a shared service,
reaps a subprocess, retries a tool, or supplies domain failure policy. Existing
Core process-group owners remain the sole reapers. An adapter must perform its
registered cleanup before attesting settlement, preserving primary and cleanup
errors. Detached work requires its own lifecycle proof.

## Local-function example

```python
import asyncio
from concurrent.futures import ThreadPoolExecutor

from alphacore.execution.cancellation import OperationControl
from alphacore.execution.concurrency import ResourceLimits, ResourceOwner
from alphacore.execution.thread_work import ThreadWork


def calculate(control):
    control.check()
    return 6 * 7


async def main():
    owner = ResourceOwner({"local_cpu": ResourceLimits(2, 8)})
    control = OperationControl("example")
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            handle = owner.submit(
                operation_id="calculate-1",
                resource="local_cpu",
                control=control,
                factory=lambda child: ThreadWork("calculate-1", pool, calculate, child),
            )
            value = await handle.result()
            proof = await handle.settlement()
            assert not proof.cleanup_errors
            print(value)
        finally:
            report = await owner.aclose(timeout=1.0)
            assert report.closed and not report.cleanup_errors


asyncio.run(main())
```

`ThreadWork` only attests that its local executor future completed, including
the function's `finally` blocks. A queued executor future can be cancelled;
executing Python threads cannot be forcibly stopped. The function may inspect
the control token, but a noncooperative function still holds capacity until it
returns. This adapter is inappropriate for a function that merely launches or
abandons remote computation. It retains the caller's executor and does not
close it. The example owns its pool explicitly.

## Validation scope and compatibility

The new lifecycle tests use independently controlled result/settlement futures
and real thread-pool workers. They cover bounded admission, FIFO conflicts,
multi-claim atomicity, queued/running stops, deadlines, result/settlement waiter
cancellation, failed observers/factories, explicit reconciliation, cleanup errors,
cross-thread/loop consumers and close races. Existing sandbox-token consumers
need regression coverage because their token is now imported from its canonical
dependency-free module. An installed base-only probe must also import these
modules and execute the example without optional dependencies.

There are no new package dependencies, CLI/YAML keys or serialized wire schemas.
New foundation source changes the package identity; identity-bound consumers
must follow their existing explicit setup-rebinding rules. This change does not
qualify a new cross-repository wheel combination, remote generation abort,
simulator cleanup, training behavior or performance. Actual commands and results
are recorded in the [November 16 candidate validation record](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/concurrency-candidate-validation.md).

That historical candidate record retains its original review and delivery
status. Select current deployment evidence through the
[compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md).
