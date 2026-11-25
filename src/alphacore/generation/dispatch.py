"""Managed single-request generation over an explicitly shared resource owner.

Only the facade is passed to consumers. Transport calls use the raw backend's
public validation path; no backend-private generation hooks are bypassed. The
owner loop hosts async transports, while sync transports use persistent workers.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import math
import threading
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, replace

from alphacore.execution.cancellation import OperationControl
from alphacore.execution.concurrency import (
    CleanupFailure,
    CloseReport,
    OperationHandle,
    ResourceOwner,
    Settlement,
    _observe,
    _wait,
)

from .base import (
    CapabilityError,
    GenerationBackend,
    GenerationDispatchCapabilities,
    GenerationError,
    GenerationRequest,
    GenerationResponse,
    _verify_request_identities,
    verify_batch_identity,
    with_backend_metadata,
)


class GenerationSettlementUnknown(GenerationError):
    """Local transport ended without evidence that provider work stopped."""


class GenerationCleanupError(GenerationError):
    def __init__(self, report: CloseReport):
        self.report = report
        super().__init__(
            f"Generation cleanup incomplete: {report.unresolved_operation_ids}; "
            f"{len(report.cleanup_errors)} cleanup error(s)"
        )


@dataclass
class _DispatchState:
    control: OperationControl
    entered_backend: bool = False
    pending: int = 0
    boundary_known: bool = False
    evidence: str = "Provider completion unconfirmed"

    @property
    def in_flight(self):
        return not self.boundary_known or self.pending > 0


_ACTIVE: ContextVar[_DispatchState | None] = ContextVar("generation_dispatch", default=None)


def _provider_not_started() -> None:
    state = _ACTIVE.get()
    if state is not None and state.pending == 0:
        state.boundary_known = True
        state.evidence = "Provider dispatch did not start"


def _provider_started() -> None:
    state = _ACTIVE.get()
    if state is not None:
        state.control.check()
        state.pending += 1
        state.boundary_known = True


def _provider_rejected(error: BaseException) -> None:
    """Record provider evidence carried by a failed provider call.

    A client-error rejection (4xx other than 408) is the provider's own answer
    for this request: it refused the work, and nothing is still running. An
    intermediary's 5xx, a 408, or a connection failure proves nothing about the
    provider and leaves the boundary unconfirmed for explicit reconciliation.
    """
    state = _ACTIVE.get()
    if state is None:
        return
    status = getattr(error, "status_code", None)
    if isinstance(status, bool) or not isinstance(status, int):
        return
    if not 400 <= status < 500 or status == 408:
        return
    if state.pending:
        state.pending -= 1
    state.boundary_known = True
    state.evidence = f"Provider rejected the request: HTTP {status}"


def _provider_finished() -> None:
    state = _ACTIVE.get()
    if state is not None:
        if state.pending:
            state.pending -= 1
        state.boundary_known = True
        state.evidence = "Provider response received completely"


class _CombinedControl:
    def __init__(self, active, legacy):
        self.active, self.legacy = active, legacy

    def check(self):
        self.active.check()
        if self.legacy is not None:
            self.legacy.check()

    def remaining_seconds(self):
        self.check()
        values = [self.active.remaining_seconds()]
        if self.legacy is not None:
            values.append(self.legacy.remaining_seconds())
        return min((v for v in values if v is not None), default=None)


def _generation_control(legacy=None):
    state = _ACTIVE.get()
    return legacy if state is None else _CombinedControl(state.control, legacy)


class _GenerationWork:
    def __init__(
        self, backend, request, control, operation_id, capabilities, executor, identity, semaphore
    ):
        self._backend = backend
        self._request = request
        self._state = _DispatchState(control)
        self._operation_id = operation_id
        self._capabilities = capabilities
        self._identity = identity
        self._semaphore = semaphore
        self._acquire_task = None
        self._stop_proof: Settlement | None = None
        if capabilities.mode == "thread":
            self._future = executor.submit(self._sync)
            self._task = None
        else:
            self._future = None
            self._task = asyncio.create_task(_observe(self._async()))

    def _validated(self, response):
        if not isinstance(response, GenerationResponse):
            raise GenerationError("Managed backend must return GenerationResponse")
        verify_batch_identity([self._request], [response])
        if self._capabilities.remote:
            if self._state.pending:
                raise GenerationSettlementUnknown("A previous provider attempt remains unconfirmed")
            if not self._state.boundary_known:
                self._state.boundary_known = True
                self._state.evidence = "Validated complete generation response received"
        self._state.control.check()
        return with_backend_metadata(
            response,
            {"generation_dispatch": {**self._identity, "operation_id": self._operation_id}},
        )

    def _sync(self):
        token = _ACTIVE.set(self._state)
        try:
            self._state.control.check()
            self._state.entered_backend = True
            return self._validated(self._backend.generate(self._request))
        finally:
            _ACTIVE.reset(token)

    async def _async(self):
        token = _ACTIVE.set(self._state)
        acquired = False
        try:
            self._state.control.check()
            self._acquire_task = asyncio.create_task(self._semaphore.acquire())
            await self._acquire_task
            acquired = True
            self._state.control.check()
            self._state.entered_backend = True
            responses = list(await self._backend.agenerate_batch([self._request]))
            verify_batch_identity([self._request], responses)
            return self._validated(responses[0])
        finally:
            if acquired:
                self._semaphore.release()
            _ACTIVE.reset(token)

    async def result(self):
        if self._future is not None:
            return await _wait(self._future)
        succeeded, value = await asyncio.shield(self._task)
        if not succeeded:
            raise value
        return value

    def request_cancel(self, reason):
        self._state.control.cancel(reason)
        if self._future is not None:
            self._future.cancel()  # Only succeeds before local execution starts.
        if self._acquire_task is not None and not self._acquire_task.done():
            self._acquire_task.cancel()  # Admission wait only; no provider request exists yet.
        # A local stop request alone says nothing about remote completion.

    def accept_stop_proof(self, proof: Settlement) -> bool:
        """Stop awaiting an async transport after independent remote stop proof."""
        if (
            self._task is None
            or self._task.done()
            or not self._capabilities.remote
            or not self._state.entered_backend
            or not self._state.in_flight
            or self._stop_proof is not None
        ):
            return False
        self._stop_proof = proof
        self._task.cancel()
        return True

    async def settlement(self):
        if self._future is not None:
            completed = concurrent.futures.Future()
            self._future.add_done_callback(lambda done: completed.set_result(None))
            await _wait(completed)
            cancelled = self._future.cancelled()
            failed = not cancelled and self._future.exception() is not None
        else:
            succeeded, _ = await asyncio.shield(self._task)
            if self._stop_proof is not None:
                return self._stop_proof
            cancelled, failed = False, not succeeded
        never_started = not self._state.entered_backend
        if self._capabilities.remote and not never_started and self._state.in_flight:
            raise GenerationSettlementUnknown(
                f"Provider stop unconfirmed for request {self._request.request_id!r}; "
                f"operation {self._operation_id!r} requires explicit reconciliation"
            )
        cancelled = cancelled or (never_started and self._state.control.cancelled)
        outcome = "cancelled" if cancelled else "failed" if failed else "completed"
        evidence = (
            "Provider dispatch did not start"
            if never_started
            else self._state.evidence
            if self._capabilities.remote
            else "Local generation operation completed"
        )
        return Settlement(self._operation_id, outcome, evidence)


@dataclass
class _Submission:
    control: OperationControl
    unsubscribe: object = None
    handle: OperationHandle | None = None


class GenerationDispatcher:
    """Own one raw backend binding; borrow the explicitly injected ResourceOwner.

    A backend opts in with dispatch_capabilities. owns_backend transfers only
    the backend/client lifetime, never ownership of the resource owner/service.
    """

    def __init__(
        self,
        backend: GenerationBackend,
        *,
        owner: ResourceOwner,
        resource: str,
        control: OperationControl | None = None,
        owns_backend: bool = False,
    ):
        if not isinstance(backend, GenerationBackend) or isinstance(
            backend, BoundGenerationBackend
        ):
            raise TypeError("Dispatcher requires an unbound GenerationBackend")
        if not isinstance(owner, ResourceOwner):
            raise TypeError("owner must be a ResourceOwner")
        limits = owner.resource_limits(resource)
        capabilities = backend.dispatch_capabilities
        if not isinstance(capabilities, GenerationDispatchCapabilities):
            raise CapabilityError("Backend does not support managed generation dispatch")
        if capabilities.mode == "async" and not callable(getattr(backend, "agenerate_batch", None)):
            raise CapabilityError("Async backend must expose public agenerate_batch")
        if control is not None and not isinstance(control, OperationControl):
            raise TypeError("control must be an OperationControl")
        if type(owns_backend) is not bool:
            raise TypeError("owns_backend must be boolean")
        self._raw = backend
        self._owner, self._resource = owner, resource
        self._capabilities, self._limits = capabilities, limits
        self._scope_id = "generation-" + uuid.uuid4().hex
        self._control = (
            OperationControl(self._scope_id) if control is None else control.child(self._scope_id)
        )
        self._owns_backend = owns_backend
        self._lock = threading.RLock()
        self._entries: dict[str, _Submission] = {}
        self._sequence = 0
        self._closing = False
        self._cleanup_started = False
        self._closed = threading.Event()
        self._cleanup_errors: list[CleanupFailure] = []
        self._semaphore = None
        try:
            self._executor = (
                concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(limits.max_running, capabilities.max_concurrency),
                    thread_name_prefix="alphacore-generation",
                )
                if capabilities.mode == "thread"
                else None
            )
        except BaseException:
            self._control.close()
            raise
        self._facade = BoundGenerationBackend(self)

    @property
    def backend(self) -> BoundGenerationBackend:
        return self._facade

    def is_bound_to(self, owner: ResourceOwner, resource: str) -> bool:
        """Check the actual admission binding without exposing owner internals."""
        return self._owner is owner and self._resource == resource

    def submit(self, request: GenerationRequest, *, control: OperationControl | None = None):
        self._owner.resource_limits(self._resource)  # Reject inherited owners before taking locks.
        if not isinstance(request, GenerationRequest):
            raise TypeError("submit requires GenerationRequest")
        _verify_request_identities([request])
        # Freeze mutable caller inputs before admission/queuing.
        request = replace(
            request,
            messages=copy.deepcopy([dict(m) for m in request.messages]),
            tools=copy.deepcopy([dict(t) for t in request.tools]),
            provider_options=copy.deepcopy(dict(request.provider_options)),
        )
        if control is not None and not isinstance(control, OperationControl):
            raise TypeError("control must be an OperationControl")
        with self._lock:
            if self._closing:
                raise GenerationError("Generation dispatcher is closing")
            self._sequence += 1
            operation_id = f"{self._scope_id}:{self._sequence}"
            scope = self._control.child(
                operation_id, deadline=None if control is None else control.deadline
            )
            subscription = _Submission(scope)
            if control is not None:
                subscription.unsubscribe = control.add_callback(
                    lambda: scope.cancel(control.reason)
                )
            self._entries[operation_id] = subscription
        # Do not hold our lock while waiting on the owner loop: a settlement
        # callback on that loop must be able to remove an earlier submission.
        try:
            handle = self._owner.submit(
                operation_id=operation_id,
                resource=self._resource,
                control=scope,
                factory=lambda child: self._start_work(request, child, operation_id),
            )
        except BaseException:
            self._completed(operation_id)
            raise
        with self._lock:
            subscription.handle = handle
        handle.add_settlement_callback(lambda proof: self._completed(operation_id))
        return handle

    def _start_work(self, request, child, operation_id):
        # Factories are serialized on the persistent owner loop, including
        # creating the backend-local async admission primitive on that loop.
        if self._capabilities.mode == "async" and self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._capabilities.max_concurrency)
        return _GenerationWork(
            self._raw,
            request,
            child,
            operation_id,
            self._capabilities,
            self._executor,
            self._identity(),
            self._semaphore,
        )

    def _identity(self):
        return {
            "resource": self._resource,
            "max_running": self._limits.max_running,
            "max_pending": self._limits.max_pending,
            "mode": self._capabilities.mode,
        }

    def _completed(self, operation_id):
        with self._lock:
            entry = self._entries.pop(operation_id, None)
        if entry is not None:
            entry.control.close()
            if entry.unsubscribe is not None:
                entry.unsubscribe()
        self._kick_cleanup()

    def request_stop(self, reason="generation closing"):
        self._owner.resource_limits(self._resource)
        self._control.cancel(reason)

    def _kick_cleanup(self):
        with self._lock:
            if not self._closing or self._entries or self._cleanup_started:
                return
            self._cleanup_started = True
        try:
            threading.Thread(
                target=self._cleanup, name="alphacore-generation-close", daemon=True
            ).start()
        except BaseException as error:
            with self._lock:
                self._cleanup_errors.append(CleanupFailure(self._scope_id, error))
            self._control.close()
            self._closed.set()

    def _cleanup(self):
        try:
            actions = []
            if self._executor is not None:
                actions.append(lambda: self._executor.shutdown(wait=True, cancel_futures=True))
            if self._owns_backend and callable(getattr(self._raw, "close", None)):
                actions.append(self._raw.close)
            for action in actions:
                try:
                    action()
                except BaseException as error:
                    with self._lock:
                        self._cleanup_errors.append(CleanupFailure(self._scope_id, error))
        finally:
            self._control.close()
            self._closed.set()

    def close(self, timeout=1.0):
        self._owner.resource_limits(self._resource)
        if type(timeout) not in {int, float} or not math.isfinite(timeout) or timeout < 0:
            raise ValueError("timeout must be finite and nonnegative")
        if self._owner.in_owner_thread:
            raise RuntimeError("Use aclose instead of blocking the resource owner loop")
        with self._lock:
            self._closing = True
        self.request_stop()
        self._kick_cleanup()
        self._closed.wait(timeout)
        with self._lock:
            unresolved = tuple(self._entries)
            if not unresolved and not self._closed.is_set():
                unresolved = (self._scope_id + ":cleanup",)
            return CloseReport(
                self._closed.is_set() and not self._cleanup_errors,
                unresolved,
                tuple(self._cleanup_errors),
            )

    async def aclose(self, timeout=1.0):
        return await asyncio.to_thread(self.close, timeout)

    def _submit_batch(self, requests):
        requests = list(requests)
        if any(not isinstance(r, GenerationRequest) for r in requests):
            raise TypeError("batch requires GenerationRequest values")
        _verify_request_identities(requests)
        handles = []
        try:
            for request in requests:
                handles.append(self.submit(request))
        except BaseException:
            for handle in handles:
                handle.request_cancel("batch admission failed")
            raise
        return requests, handles


class BoundGenerationBackend(GenerationBackend):
    """All public generation paths enter the same dispatcher and owner once."""

    def __init__(self, dispatcher: GenerationDispatcher):
        self._dispatcher = dispatcher

    @property
    def capabilities(self):
        return self._dispatcher._raw.capabilities

    @property
    def run_identity(self):
        d = self._dispatcher
        identity = copy.deepcopy(getattr(d._raw, "run_identity", {}))
        return {
            **identity,
            "generation_dispatch": d._identity(),
        }

    @property
    def current_provenance(self):
        return self._dispatcher._raw.current_provenance

    def update_weights_version(self, version):
        d = self._dispatcher
        d._owner.resource_limits(d._resource)
        with d._lock:
            if d._closing or any(
                entry.handle is None or not entry.handle.settlement_done
                for entry in d._entries.values()
            ):
                raise GenerationError("Weights can change only after dispatcher settlement")
            return d._raw.update_weights_version(version)

    def submit(self, request, *, control=None):
        return self._dispatcher.submit(request, control=control)

    def _generate_batch(self, requests):
        d = self._dispatcher
        if d._owner.in_owner_thread:
            raise GenerationError("Use agenerate_batch on the resource owner loop")
        requests, handles = d._submit_batch(requests)
        try:
            for future in concurrent.futures.as_completed(handle._result for handle in handles):
                future.result()
            results = [handle.result_blocking() for handle in handles]
            for handle in handles:
                handle.settlement_blocking()
        except BaseException:
            for handle in handles:
                handle.request_cancel("batch wait ended")
            raise
        verify_batch_identity(requests, results)
        return results

    async def agenerate(self, request):
        return (await self.agenerate_batch([request]))[0]

    async def agenerate_batch(self, requests):
        requests, handles = self._dispatcher._submit_batch(requests)
        waiters = [asyncio.create_task(_observe(handle.result())) for handle in handles]
        try:
            for waiter in asyncio.as_completed(waiters):
                succeeded, value = await waiter
                if not succeeded:
                    raise value
            await asyncio.gather(*(handle.settlement() for handle in handles))
            results = [handle.result_blocking() for handle in handles]
            verify_batch_identity(requests, results)
            return results
        except BaseException:
            for handle in handles:
                handle.request_cancel("batch wait ended")
            raise
        finally:
            for waiter in waiters:
                waiter.cancel()
            await asyncio.gather(*waiters, return_exceptions=True)

    def terminate(self, reason="generation closing"):
        self._dispatcher.request_stop(reason)

    def close(self):
        report = self._dispatcher.close()
        if not report.closed or report.cleanup_errors:
            raise GenerationCleanupError(report)
