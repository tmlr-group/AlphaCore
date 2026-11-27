"""Physical settlement for a local function on a caller-owned thread pool.

This adapter proves only that the local function returned (including its finally
blocks). It must not represent detached or remote computation whose lifetime
outlasts that function; those transports need their own OwnedWork adapter.
"""

from __future__ import annotations

import concurrent.futures
from collections.abc import Callable
from typing import Generic, TypeVar

from .cancellation import OperationControl
from .concurrency import Settlement, _wait

T = TypeVar("T")


class ThreadWork(Generic[T]):
    """Construct inside ResourceOwner's factory, after admission.

    The caller retains the executor; cancellation signals the function and may
    prevent a not-yet-started future. It never kills an executing Python thread.
    """

    def __init__(
        self,
        operation_id: str,
        executor: concurrent.futures.ThreadPoolExecutor,
        function: Callable[[OperationControl], T],
        control: OperationControl,
    ) -> None:
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ValueError("operation_id must be a nonempty string")
        if not isinstance(executor, concurrent.futures.ThreadPoolExecutor):
            raise TypeError("ThreadWork requires a caller-owned ThreadPoolExecutor")
        if not callable(function) or not isinstance(control, OperationControl):
            raise TypeError("ThreadWork requires a function and OperationControl")
        self._operation_id = operation_id
        self._control = control
        self._future = executor.submit(function, control)

    async def result(self) -> T:
        return await _wait(self._future)

    def request_cancel(self, reason: str) -> None:
        self._control.cancel(reason)
        self._future.cancel()

    async def settlement(self) -> Settlement:
        completed = concurrent.futures.Future()
        self._future.add_done_callback(lambda done: completed.set_result(None))
        # Wait only for physical completion. Worker exceptions classify the
        # outcome below; cancelling this observer must never attest settlement.
        await _wait(completed)
        if self._future.cancelled():
            outcome = "cancelled"
        elif self._future.exception() is not None:
            outcome = "failed"
        else:
            outcome = "completed"
        return Settlement(self._operation_id, outcome, "Local executor future completed")
