"""Dependency-free cooperative cancellation and scoped absolute deadlines."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable

_logger = logging.getLogger(__name__)


class CancellationToken:
    """Thread-safe signal; callbacks must be short and must not block."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: dict[object, Callable[[], None]] = {}

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks = tuple(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            self._notify(callback)

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)

    def add_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Subscribe without a lost-wakeup race; return an idempotent unsubscribe.

        An already cancelled token notifies synchronously. An unsubscribe cannot
        retract a callback already claimed by a concurrent cancel. Exceptions
        are logged and do not prevent delivery to other subscribers.
        """
        if not callable(callback):
            raise TypeError("callback must be callable")
        key = object()
        with self._lock:
            cancelled = self._event.is_set()
            if not cancelled:
                self._callbacks[key] = callback
        if cancelled:
            self._notify(callback)

        def unsubscribe() -> None:
            with self._lock:
                self._callbacks.pop(key, None)

        return unsubscribe

    @staticmethod
    def _notify(callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:
            _logger.exception("Cancellation callback failed")


class OperationCancelled(RuntimeError):
    """Dispatch stopped; this exception does not prove physical settlement."""


class OperationDeadlineExceeded(TimeoutError):
    """The operation's absolute deadline expired, including admission waiting."""


class OperationControl(CancellationToken):
    """A scope inherits parent stop and cannot extend its parent's deadline.

    Deadlines use time.monotonic(), not a persisted cross-process timestamp.
    ResourceOwner arms deadline wakeups; standalone users call check(). close()
    only detaches parent notification, and belongs after the scope is finished.
    """

    def __init__(
        self,
        scope_id: str,
        *,
        deadline: float | None = None,
        parent: OperationControl | None = None,
    ) -> None:
        if not isinstance(scope_id, str) or not scope_id.strip():
            raise ValueError("scope_id must be a nonempty string")
        if deadline is not None and (
            isinstance(deadline, bool)
            or not isinstance(deadline, (int, float))
            or not math.isfinite(deadline)
        ):
            raise ValueError("deadline must be a finite absolute monotonic time")
        if parent is not None and not isinstance(parent, OperationControl):
            raise TypeError("parent must be an OperationControl")
        super().__init__()
        self.scope_id = scope_id
        inherited = None if parent is None else parent.deadline
        self._deadline = (
            inherited
            if deadline is None
            else deadline
            if inherited is None
            else min(deadline, inherited)
        )
        self._reason_lock = threading.Lock()
        self._reason: str | None = None
        self._unsubscribe = None
        if parent is not None:
            self._unsubscribe = parent.add_callback(lambda: self.cancel(parent.reason))

    @property
    def deadline(self) -> float | None:
        return self._deadline

    @property
    def reason(self) -> str:
        with self._reason_lock:
            return self._reason or "cancelled"

    def cancel(self, reason: str = "cancelled") -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("cancellation reason must be a nonempty string")
        with self._reason_lock:
            if self._reason is None:
                self._reason = reason
        super().cancel()

    def check(self) -> None:
        if self.cancelled:
            raise OperationCancelled(self.reason)
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise OperationDeadlineExceeded(f"Deadline expired for {self.scope_id}")

    def child(self, scope_id: str, *, deadline: float | None = None) -> OperationControl:
        return OperationControl(scope_id, deadline=deadline, parent=self)

    def remaining_seconds(self) -> float | None:
        self.check()
        return None if self.deadline is None else max(0.0, self.deadline - time.monotonic())

    def close(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
