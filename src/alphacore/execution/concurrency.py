"""Process-local admission with physical settlement separate from result waiting.

One owner has one private event-loop thread. submit/cancel/close may be called
from other threads, and handles may be awaited on different caller loops. Work
factories and lifecycle methods run on the owner loop and must not block it.
Only an explicit Settlement releases capacity: cancelling a waiter, a failed
result, or a broken settlement observer never proves that work has stopped.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import logging
import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Generic, Literal, Protocol, TypeVar

from .cancellation import OperationCancelled, OperationControl, OperationDeadlineExceeded

T = TypeVar("T")


class AdmissionQueueFull(RuntimeError):
    """The resource's bounded pending queue cannot accept another operation."""


class OwnerClosed(RuntimeError):
    """The owner is closing or has stopped; new work is forbidden."""


class OwnerProcessMismatch(RuntimeError):
    """An inherited owner/handle cannot operate in a different process."""


class WorkProtocolError(RuntimeError):
    """A work adapter did not supply a valid lifecycle contract."""


def _name(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a nonempty string")


def _timeout(value: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("timeout must be a finite nonnegative number")
    return float(value)


@dataclass(frozen=True, slots=True)
class ResourceLimits:
    max_running: int
    max_pending: int

    def __post_init__(self) -> None:
        for name in ("max_running", "max_pending"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class ConflictClaim:
    """Trusted caller-defined process-local key; Core does not infer isolation."""

    key: str
    mode: Literal["shared", "exclusive"] = "exclusive"

    def __post_init__(self) -> None:
        _name(self.key, "conflict key")
        if self.mode not in {"shared", "exclusive"}:
            raise ValueError("conflict mode must be shared or exclusive")


@dataclass(frozen=True, slots=True)
class Settlement:
    """Adapter attestation of physical completion, including owned cleanup.

    evidence must describe actual completion/stop proof, never merely a client
    timeout or a disconnected waiter. Core validates shape, not external truth.
    cleanup_errors preserves failures even when physical completion is known.
    """

    operation_id: str
    outcome: Literal["completed", "cancelled", "failed"]
    evidence: str
    cleanup_errors: tuple[BaseException, ...] = ()

    def __post_init__(self) -> None:
        _name(self.operation_id, "operation_id")
        _name(self.evidence, "settlement evidence")
        if self.outcome not in {"completed", "cancelled", "failed"}:
            raise ValueError("invalid settlement outcome")
        if not isinstance(self.cleanup_errors, tuple) or not all(
            isinstance(error, BaseException) for error in self.cleanup_errors
        ):
            raise TypeError("cleanup_errors must be a tuple of exceptions")


class OwnedWork(Protocol[T]):
    async def result(self) -> T: ...
    def request_cancel(self, reason: str) -> None: ...
    async def settlement(self) -> Settlement: ...


@dataclass(frozen=True, slots=True)
class CleanupFailure:
    operation_id: str
    error: BaseException


@dataclass(frozen=True, slots=True)
class CloseReport:
    closed: bool
    unresolved_operation_ids: tuple[str, ...]
    cleanup_errors: tuple[CleanupFailure, ...]


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    resource: str
    running_operation_ids: tuple[str, ...]
    pending_operation_ids: tuple[str, ...]
    unknown_operation_ids: tuple[str, ...]


async def _wait(future: concurrent.futures.Future[T]) -> T:
    # Cancelling this caller's Task must not cancel a shared future or work.
    # Some supported asyncio versions replace concurrent TimeoutError objects.
    # Bridge exceptions as values to retain the exact first failure, including
    # its type, traceback and attributes, across caller event loops.
    outcome = concurrent.futures.Future()

    def complete(done):
        try:
            value = done.result()
        except BaseException as error:
            outcome.set_result((False, error))
        else:
            outcome.set_result((True, value))

    future.add_done_callback(complete)
    succeeded, value = await asyncio.shield(asyncio.wrap_future(outcome))
    if not succeeded:
        raise value
    return value


async def _observe(awaitable):
    # SystemExit/KeyboardInterrupt from an adapter must become an operation
    # outcome, not escape Task.__step and terminate the shared owner loop.
    try:
        return True, await awaitable
    except BaseException as error:
        return False, error


class OperationHandle(Generic[T]):
    def __init__(
        self,
        operation_id: str,
        control: OperationControl,
        result: concurrent.futures.Future[T],
        settlement: concurrent.futures.Future[Settlement],
    ) -> None:
        self.operation_id = operation_id
        self._pid = os.getpid()
        self._control = control
        self._result = result
        self._settlement = settlement

    async def result(self) -> T:
        self._check_process()
        return await _wait(self._result)

    async def settlement(self) -> Settlement:
        self._check_process()
        return await _wait(self._settlement)

    def request_cancel(self, reason: str = "cancelled") -> None:
        self._check_process()
        self._control.cancel(reason)

    def result_blocking(self, timeout: float | None = None) -> T:
        self._check_process()
        return self._result.result(timeout=timeout)

    def settlement_blocking(self, timeout: float | None = None) -> Settlement:
        self._check_process()
        return self._settlement.result(timeout=timeout)

    @property
    def settlement_done(self) -> bool:
        self._check_process()
        return self._settlement.done()

    def add_settlement_callback(self, callback: Callable[[Settlement], None]) -> None:
        """Notify once, including late registration; callbacks must not block."""
        self._check_process()
        if not callable(callback):
            raise TypeError("settlement callback must be callable")

        def notify(done):
            try:
                callback(done.result())
            except BaseException:
                logging.getLogger(__name__).exception("Settlement callback failed")

        self._settlement.add_done_callback(notify)

    def _check_process(self) -> None:
        if os.getpid() != self._pid:
            raise OwnerProcessMismatch("OperationHandle belongs to another process")


@dataclass(eq=False)
class _Entry:
    operation_id: str
    resource: str
    factory: Callable[[OperationControl], OwnedWork]
    control: OperationControl
    conflicts: tuple[ConflictClaim, ...]
    result: concurrent.futures.Future = field(default_factory=concurrent.futures.Future)
    settlement: concurrent.futures.Future = field(default_factory=concurrent.futures.Future)
    work: OwnedWork | None = None
    result_task: asyncio.Future | None = None
    settlement_task: asyncio.Future | None = None
    deadline_timer: asyncio.TimerHandle | None = None
    unsubscribe: Callable[[], None] | None = None
    acquired: bool = False
    started: bool = False
    result_observed: bool = False
    stop_sent: bool = False
    unknown: bool = False
    errors: list[BaseException] = field(default_factory=list)


class ResourceOwner:
    """Explicit shared owner; scope its lifetime to a run/composition.

    Limits bound waiting and physically un-settled work, not Python waiters.
    Accepted operation IDs are retained for this owner's lifetime to reject
    duplicate submission, including after completion. A timed-out close keeps
    the loop and unresolved work alive; call close again after reconciliation.
    """

    def __init__(self, resources: Mapping[str, ResourceLimits]) -> None:
        if not isinstance(resources, Mapping) or not resources:
            raise ValueError("resources must be a nonempty mapping")
        self._limits = dict(resources)
        for resource, limits in self._limits.items():
            _name(resource, "resource")
            if not isinstance(limits, ResourceLimits):
                raise TypeError("each resource must have ResourceLimits")
        self._pid = os.getpid()
        self._entries: dict[str, _Entry] = {}
        self._seen: set[str] = set()
        self._pending: list[_Entry] = []
        self._running = dict.fromkeys(self._limits, 0)
        self._claims: dict[str, list[ConflictClaim]] = {}
        self._errors: list[CleanupFailure] = []
        self._closing = False
        self._call_lock = threading.Lock()
        self._calls: set[concurrent.futures.Future] = set()
        self._stopped = threading.Event()
        self._all_done: concurrent.futures.Future[CloseReport] = concurrent.futures.Future()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run, name="alphacore-resource-owner", daemon=True
        )
        try:
            self._thread.start()
        except BaseException:
            self._loop.close()
            raise

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_forever()
        finally:
            # Publish stop under the same lock used by cross-thread scheduling,
            # before closing the loop. Otherwise a caller can enqueue into an
            # already closed loop between close() and setting this flag.
            with self._call_lock:
                self._stopped.set()
                for call in self._calls:
                    if not call.done():
                        call.set_exception(OwnerClosed("Resource owner stopped"))
                self._calls.clear()
            self._loop.close()
            report = self._report(closed=not self._entries)
            self._all_done.set_result(report)

    def resource_limits(self, resource: str) -> ResourceLimits:
        if os.getpid() != self._pid:
            raise OwnerProcessMismatch("Resource limits belong to another process")
        _name(resource, "resource")
        if resource not in self._limits:
            raise ValueError(f"Unknown resource: {resource}")
        return self._limits[resource]

    @property
    def in_owner_thread(self) -> bool:
        return os.getpid() == self._pid and threading.current_thread() is self._thread

    def _call(self, function: Callable, *args):
        if os.getpid() != self._pid:
            raise OwnerProcessMismatch("Create a new ResourceOwner in each process")
        if threading.current_thread() is self._thread:
            return function(*args)
        future = concurrent.futures.Future()

        def invoke():
            try:
                future.set_result(function(*args))
            except BaseException as error:
                future.set_exception(error)
            finally:
                with self._call_lock:
                    self._calls.discard(future)

        with self._call_lock:
            if self._stopped.is_set():
                raise OwnerClosed("Resource owner stopped")
            self._calls.add(future)
            self._loop.call_soon_threadsafe(invoke)
        return future.result()

    def _wake(self, callback: Callable, *args) -> None:
        try:
            self._loop.call_soon_threadsafe(callback, *args)
        except RuntimeError:
            if not self._stopped.is_set():
                raise

    def submit(
        self,
        *,
        operation_id: str,
        resource: str,
        factory: Callable[[OperationControl], OwnedWork[T]],
        control: OperationControl,
        conflicts: tuple[ConflictClaim, ...] = (),
    ) -> OperationHandle[T]:
        _name(operation_id, "operation_id")
        _name(resource, "resource")
        if resource not in self._limits:
            raise ValueError(f"Unknown resource: {resource}")
        if (
            not callable(factory)
            or inspect.iscoroutinefunction(factory)
            or not isinstance(control, OperationControl)
        ):
            raise TypeError("submit requires a callable factory and OperationControl")
        if not isinstance(conflicts, tuple) or not all(
            isinstance(claim, ConflictClaim) for claim in conflicts
        ):
            raise TypeError("conflicts must be a tuple of ConflictClaim")
        if len({claim.key for claim in conflicts}) != len(conflicts):
            raise ValueError("Duplicate conflict key in operation")
        return self._call(self._submit, operation_id, resource, factory, control, conflicts)

    def _submit(self, operation_id, resource, factory, control, conflicts):
        if self._closing:
            raise OwnerClosed("Resource owner is closing")
        if operation_id in self._seen:
            raise ValueError(f"Duplicate operation_id: {operation_id}")
        child = control.child(operation_id)
        entry = _Entry(operation_id, resource, factory, child, conflicts)
        try:
            child.check()
        except (OperationCancelled, OperationDeadlineExceeded) as error:
            self._seen.add(operation_id)
            entry.result.set_exception(error)
            entry.settlement.set_result(Settlement(operation_id, "cancelled", "never started"))
            child.close()
            return OperationHandle(operation_id, child, entry.result, entry.settlement)
        can_start = self._can_admit(entry, self._pending)
        waiting = sum(item.resource == resource for item in self._pending)
        if not can_start and waiting >= self._limits[resource].max_pending:
            child.close()
            raise AdmissionQueueFull(f"Pending queue full for resource {resource}")
        self._seen.add(operation_id)
        self._entries[operation_id] = entry
        entry.unsubscribe = child.add_callback(lambda: self._wake(self._cancel, entry))
        if child.deadline is not None:
            entry.deadline_timer = self._loop.call_later(
                max(0, child.deadline - time.monotonic()), self._expire, entry
            )
        if can_start:
            self._admit(entry)
        else:
            self._pending.append(entry)
        return OperationHandle(operation_id, child, entry.result, entry.settlement)

    @staticmethod
    def _conflict(left: tuple[ConflictClaim, ...], right: tuple[ConflictClaim, ...]) -> bool:
        return any(
            a.key == b.key and (a.mode == "exclusive" or b.mode == "exclusive")
            for a in left
            for b in right
        )

    def _can_admit(self, entry: _Entry, earlier: list[_Entry]) -> bool:
        if self._running[entry.resource] >= self._limits[entry.resource].max_running:
            return False
        held = tuple(claim for claims in self._claims.values() for claim in claims)
        return not self._conflict(entry.conflicts, held) and not any(
            self._conflict(entry.conflicts, item.conflicts) for item in earlier
        )

    def _admit(self, entry: _Entry) -> None:
        entry.acquired = True
        self._running[entry.resource] += 1
        self._claims[entry.operation_id] = list(entry.conflicts)
        # Give stop/deadline checks one final boundary before starting effects.
        self._loop.call_soon(self._start, entry)

    def _drain(self) -> None:
        earlier: list[_Entry] = []
        for entry in tuple(self._pending):
            if self._can_admit(entry, earlier):
                self._pending.remove(entry)
                self._admit(entry)
            else:
                earlier.append(entry)

    def _start(self, entry: _Entry) -> None:
        if entry.operation_id not in self._entries or entry.settlement.done():
            return
        try:
            entry.control.check()
        except (OperationCancelled, OperationDeadlineExceeded) as error:
            self._stop(entry, error)
            return
        entry.started = True
        try:
            entry.work = entry.factory(entry.control)
            if inspect.iscoroutine(entry.work):
                entry.work.close()
                raise WorkProtocolError("Factory must synchronously return OwnedWork")
            if not all(
                callable(getattr(entry.work, name, None))
                for name in ("result", "settlement", "request_cancel")
            ):
                raise WorkProtocolError("Factory must return OwnedWork")
        except BaseException as error:
            entry.result_observed = True
            self._publish_error(entry, error)
            self._unknown(entry, error)
            return
        try:
            entry.result_task = self._loop.create_task(_observe(entry.work.result()))
            entry.result_task.add_done_callback(lambda future: self._result_done(entry, future))
        except BaseException as error:
            entry.result_observed = True
            self._publish_error(entry, error)
        try:
            entry.settlement_task = self._loop.create_task(_observe(entry.work.settlement()))
            entry.settlement_task.add_done_callback(
                lambda future: self._settlement_done(entry, future)
            )
        except BaseException as error:
            self._unknown(entry, error)
        if entry.control.cancelled:
            self._cancel(entry)

    @staticmethod
    def _publish_error(entry: _Entry, error: BaseException) -> None:
        if not entry.result.done():
            entry.result.set_exception(error)

    def _result_done(self, entry: _Entry, future: asyncio.Future) -> None:
        entry.result_observed = True
        try:
            succeeded, value = future.result()
        except BaseException as error:
            self._publish_error(entry, error)
        else:
            if not succeeded:
                self._publish_error(entry, value)
            elif not entry.result.done():
                entry.result.set_result(value)
        self._finish(entry)

    def _unknown(self, entry: _Entry, error: BaseException) -> None:
        entry.unknown = True
        entry.errors.append(error)
        self._errors.append(CleanupFailure(entry.operation_id, error))
        self._publish_error(entry, error)

    def _settlement_done(self, entry: _Entry, future: asyncio.Future) -> None:
        try:
            succeeded, settlement = future.result()
            if not succeeded:
                raise settlement
            self._validate_settlement(entry, settlement)
        except BaseException as error:
            self._unknown(entry, error)
        else:
            self._settle(entry, settlement)

    @staticmethod
    def _validate_settlement(entry: _Entry, settlement: Settlement) -> None:
        if not isinstance(settlement, Settlement) or settlement.operation_id != entry.operation_id:
            raise WorkProtocolError("Settlement must match the admitted operation_id")

    def _settle(self, entry: _Entry, settlement: Settlement) -> None:
        if entry.settlement.done():
            raise WorkProtocolError("Operation already settled")
        for error in settlement.cleanup_errors:
            self._errors.append(CleanupFailure(entry.operation_id, error))
        settlement = replace(
            settlement, cleanup_errors=tuple(entry.errors) + settlement.cleanup_errors
        )
        entry.unknown = False
        if entry in self._pending:
            self._pending.remove(entry)
        if entry.acquired:
            entry.acquired = False
            self._running[entry.resource] -= 1
            self._claims.pop(entry.operation_id)
        if not self._closing:
            self._drain()
        entry.settlement.set_result(settlement)
        self._finish(entry)

    def _finish(self, entry: _Entry) -> None:
        if not entry.settlement.done() or not entry.result_observed:
            return
        if entry.deadline_timer is not None:
            entry.deadline_timer.cancel()
        if entry.unsubscribe is not None:
            entry.unsubscribe()
        entry.control.close()
        self._entries.pop(entry.operation_id, None)
        if self._closing and not self._entries:
            self._loop.call_soon(self._loop.stop)

    def _expire(self, entry: _Entry) -> None:
        self._stop(entry, OperationDeadlineExceeded(f"Deadline expired for {entry.operation_id}"))

    def _cancel(self, entry: _Entry) -> None:
        self._stop(entry, OperationCancelled(entry.control.reason))

    def _stop(self, entry: _Entry, error: BaseException) -> None:
        if entry.operation_id not in self._entries:
            return
        self._publish_error(entry, error)
        if not entry.started:
            entry.result_observed = True
            self._settle(entry, Settlement(entry.operation_id, "cancelled", "never started"))
        elif not entry.stop_sent:
            entry.stop_sent = True
            entry.control.cancel(str(error))
            if entry.work is not None:
                try:
                    returned = entry.work.request_cancel(str(error))
                    if inspect.isawaitable(returned):
                        if inspect.iscoroutine(returned):
                            returned.close()
                        raise WorkProtocolError(
                            "request_cancel must be synchronous and nonblocking"
                        )
                except BaseException as stop_error:
                    entry.errors.append(stop_error)
                    self._errors.append(CleanupFailure(entry.operation_id, stop_error))

    def snapshot(self) -> tuple[ResourceSnapshot, ...]:
        def read():
            return tuple(
                ResourceSnapshot(
                    resource,
                    tuple(
                        e.operation_id
                        for e in self._entries.values()
                        if e.resource == resource and e.acquired
                    ),
                    tuple(e.operation_id for e in self._pending if e.resource == resource),
                    tuple(
                        e.operation_id
                        for e in self._entries.values()
                        if e.resource == resource and e.unknown
                    ),
                )
                for resource in self._limits
            )

        return self._call(read)

    def reconcile(self, settlement: Settlement) -> None:
        """Supply independent completion proof for an unresolved operation.

        Unknown settlements can be resolved directly. A stopped adapter with
        a pending observer may accept the proof and finish its local cleanup.
        In that case its observer still controls when capacity is released.
        """
        if not isinstance(settlement, Settlement):
            raise TypeError("reconcile requires Settlement proof")

        def apply():
            entry = self._entries.get(settlement.operation_id)
            if entry is not None and not entry.settlement.done():
                self._validate_settlement(entry, settlement)
                if entry.unknown:
                    self._settle(entry, settlement)
                    return
                if entry.stop_sent:
                    accept_proof = getattr(entry.work, "accept_stop_proof", None)
                    if callable(accept_proof) and accept_proof(settlement):
                        return
            raise WorkProtocolError(
                "Only an unknown settlement or a stopped adapter that accepts proof "
                "can be reconciled"
            )

        self._call(apply)

    def _report(self, *, closed: bool = False) -> CloseReport:
        return CloseReport(closed, tuple(self._entries), tuple(self._errors))

    def _begin_close(self) -> None:
        self._closing = True
        for entry in tuple(self._entries.values()):
            self._stop(entry, OperationCancelled("Resource owner closing"))
        if not self._entries:
            self._loop.call_soon(self._loop.stop)

    def close(self, timeout: float = 1.0) -> CloseReport:
        """Bound waiting, not work lifetime; unresolved permits stay owned."""
        timeout = _timeout(timeout)
        if threading.current_thread() is self._thread:
            raise RuntimeError("Do not block close() on the resource owner loop")
        deadline = time.monotonic() + timeout
        try:
            self._call(self._begin_close)
        except OwnerClosed:
            return self._all_done.result()
        try:
            report = self._all_done.result(timeout=max(0, deadline - time.monotonic()))
        except concurrent.futures.TimeoutError:
            try:
                return self._call(self._report)
            except OwnerClosed:
                return self._all_done.result()
        self._thread.join(timeout=max(0, deadline - time.monotonic()))
        return report

    async def aclose(self, timeout: float = 1.0) -> CloseReport:
        return await asyncio.to_thread(self.close, timeout)
