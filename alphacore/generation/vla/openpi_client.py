"""Bounded sequential OpenPI transport; caller callbacks own identity policy."""

from __future__ import annotations

import math
import socket
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from contextvars import copy_context
from typing import Any, TypeVar

from .openpi_connection import OpenPIConnection

_T = TypeVar("_T")


def _call_with_deadline(
    fn: Callable[[], _T],
    timeout_s: float,
    failure: str,
    *,
    progress_probe: Callable[[], None] | None = None,
    deadline: float | None = None,
) -> _T:
    """Run ``fn`` on a daemon thread and raise ``TimeoutError`` past the deadline.

    Daemon on purpose: an abandoned call may stay blocked on the socket
    forever, and it must not keep the process alive at exit.

    The budget includes dispatch. A worker's completion time determines
    validity even if the caller resumes later; an absolute deadline keeps
    a multi-stage operation within its original budget.
    """
    deadline = time.monotonic() + timeout_s if deadline is None else deadline
    timed_out = f"{failure} exceeded {timeout_s}s; call abandoned (no retry)"
    if time.monotonic() >= deadline:
        raise TimeoutError(timed_out)
    outcome: list[_T] = []
    error: list[BaseException] = []
    finished_at: float | None = None

    def run() -> None:
        nonlocal finished_at
        try:
            outcome.append(fn())
        except BaseException as exc:  # surfaced to the caller below
            error.append(exc)
        finally:
            finished_at = time.monotonic()

    captured_context = copy_context()
    worker = threading.Thread(
        target=lambda: captured_context.run(run), daemon=True, name="openpi-policy-call"
    )
    worker.start()
    while finished_at is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        worker.join(min(0.1, remaining) if progress_probe is not None else remaining)
        if finished_at is None and progress_probe is not None:
            progress_probe()
    # Completion belongs to the worker's clock, not the caller's next time slice.
    # A late result is invalid even if the worker has exited before we resume.
    if finished_at is None or finished_at > deadline:
        raise TimeoutError(timed_out)
    if error:
        raise error[0]
    return outcome[0]


def _close_client(client: Any) -> None:
    """Close the transport through its explicit lifecycle contract."""
    client.close()


def _positive_finite_timeout(value: Any, *, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite positive number")
    try:
        normalized = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a finite positive number") from exc
    if not math.isfinite(normalized) or normalized <= 0:
        raise ValueError(f"{name} must be a finite positive number")
    return normalized


def _validate_init_options(
    *,
    expected: Mapping[str, Any],
    startup_timeout_s: float,
    infer_timeout_s: float,
    startup_probe: Callable[[], None] | None,
    validate_expected: Callable[[Mapping[str, Any]], dict[str, Any]],
    validate_metadata: Callable[[Any, Mapping[str, Any]], dict[str, Any]],
    client_identity: str,
    client_factory: Callable[..., Any],
) -> tuple[float, float, dict[str, Any]]:
    if not callable(validate_expected) or not callable(validate_metadata):
        raise TypeError("both identity validators must be callable")
    if not isinstance(client_identity, str) or not client_identity.strip():
        raise ValueError("client_identity must be a non-empty public implementation name")
    if not callable(client_factory):
        raise TypeError("client_factory must be callable")
    normalized_startup = _positive_finite_timeout(startup_timeout_s, name="startup_timeout_s")
    normalized_infer = _positive_finite_timeout(infer_timeout_s, name="infer_timeout_s")
    if startup_probe is not None and not callable(startup_probe):
        raise TypeError("startup_probe must be callable or None")
    expected_identity = validate_expected(expected)
    if not isinstance(expected_identity, Mapping):
        raise TypeError("validate_expected must return a mapping")
    return normalized_startup, normalized_infer, dict(expected_identity)


def _wait_for_tcp_ready(
    *,
    host: str,
    port: int,
    startup_timeout_s: float,
    deadline: float,
    startup_probe: Callable[[], None] | None,
) -> None:
    not_ready = f"OpenPI policy server at {host}:{port} was not ready within {startup_timeout_s}s"
    while True:
        if startup_probe is not None:
            startup_probe()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(not_ready) from None
        try:
            attempt_timeout = min(0.1 if startup_probe is not None else 5.0, remaining)
            with socket.create_connection((host, port), timeout=attempt_timeout):
                pass
            return
        except OSError:
            # Poll briefly instead of sleeping away the budget: the server
            # may come up at any moment inside the startup window.
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))


def _acquire_client(
    *,
    host: str,
    port: int,
    api_key: str | None,
    startup_timeout_s: float,
    deadline: float,
    startup_probe: Callable[[], None] | None,
    client_factory: Callable[..., Any],
) -> Any:
    handshake_not_ready = (
        f"OpenPI policy server at {host}:{port} accepted the connection but did not "
        f"complete its metadata handshake within {startup_timeout_s}s"
    )
    # An abandoned handshake may still finish after we gave up; the late
    # client must close itself, or we close it, so no live socket is
    # orphaned by a failed construction.
    gave_up = threading.Event()
    ownership_lock = threading.Lock()
    pending_client: Any | None = None

    def construct() -> Any:
        nonlocal pending_client
        client = client_factory(
            host=host, port=port, api_key=api_key, startup_timeout_s=handshake_budget
        )
        with ownership_lock:
            abandoned = gave_up.is_set()
            if not abandoned:
                pending_client = client
        if abandoned:
            with suppress(Exception):
                _close_client(client)
            raise TimeoutError(handshake_not_ready)
        return client

    handshake_budget = deadline - time.monotonic()
    if handshake_budget <= 0:
        gave_up.set()
        raise TimeoutError(handshake_not_ready) from None
    try:
        client = _call_with_deadline(
            construct,
            handshake_budget,
            "OpenPI policy server handshake",
            progress_probe=startup_probe,
            deadline=deadline,
        )
        with ownership_lock:
            pending_client = None
        return client
    except BaseException:
        with ownership_lock:
            gave_up.set()
            client, pending_client = pending_client, None
        if client is not None:
            with suppress(Exception):
                _close_client(client)
        raise


class BoundedOpenPIClient:
    """``VLAPolicy`` implementation delegating to an OpenPI policy server.

    Connects once at construction and reuses the connection for the whole
    run — the server holds the loaded model. Failures are raised to the
    caller, who classifies them (the evaluator's ``SYSTEM_INVALID``); this
    class never retries on its own. Single-consumer by design: ``infer``
    calls are not safe to run concurrently.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        api_key: str | None = None,
        expected: Mapping[str, Any],
        startup_timeout_s: float,
        infer_timeout_s: float,
        startup_probe: Callable[[], None] | None = None,
        validate_expected: Callable[[Mapping[str, Any]], dict[str, Any]],
        validate_metadata: Callable[[Any, Mapping[str, Any]], dict[str, Any]],
        client_identity: str,
        client_factory: Callable[..., Any] = OpenPIConnection,
    ) -> None:
        """Acquire a sequential connection only after explicit caller identity checks."""
        startup_timeout_s, infer_timeout_s, expected_identity = _validate_init_options(
            expected=expected,
            startup_timeout_s=startup_timeout_s,
            infer_timeout_s=infer_timeout_s,
            startup_probe=startup_probe,
            validate_expected=validate_expected,
            validate_metadata=validate_metadata,
            client_identity=client_identity,
            client_factory=client_factory,
        )
        self._client_identity = client_identity
        self._infer_timeout_s = infer_timeout_s
        self._closed = False
        self._client = None
        self._expected = expected_identity

        # startup_timeout_s is the whole startup bound: it covers every TCP
        # attempt and the metadata handshake together, so each attempt gets
        # only the budget still on the clock, never a fixed slice.
        deadline = time.monotonic() + startup_timeout_s
        _wait_for_tcp_ready(
            host=host,
            port=port,
            startup_timeout_s=startup_timeout_s,
            deadline=deadline,
            startup_probe=startup_probe,
        )
        self._client = _acquire_client(
            host=host,
            port=port,
            api_key=api_key,
            startup_timeout_s=startup_timeout_s,
            deadline=deadline,
            startup_probe=startup_probe,
            client_factory=client_factory,
        )

        try:
            metadata = validate_metadata(self._client.get_server_metadata(), self._expected)
            if not isinstance(metadata, Mapping):
                raise TypeError("validate_metadata must return a mapping")
            self._server_metadata = dict(metadata)
            if startup_probe is not None:
                startup_probe()
        except BaseException:
            # Metadata is part of construction. Any acquisition, conversion,
            # or contract failure rejects the client before inference and
            # releases the socket this incomplete instance already owns.
            self._client, client = None, self._client
            with suppress(Exception):
                _close_client(client)
            raise

    @property
    def provenance(self) -> dict[str, Any]:
        """Identity of what actually serves this policy.

        ``expected`` is what the experiment configuration declared inside the
        ``alphaapollo`` envelope. ``server_reported`` preserves the complete
        metadata frame, including upstream and future additive fields.
        """
        client = self._open_client()
        return {
            "expected": dict(self._expected),
            "server_reported": dict(self._server_metadata),
            "endpoint": client.endpoint,
            "client": self._client_identity,
            "wire_protocol": "openpi_client.websocket_client_policy.WebsocketClientPolicy",
        }

    def infer(self, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        """Delegate one inference to the server, bounded, without retry."""
        client = self._open_client()
        try:
            return _call_with_deadline(
                # Snapshot before crossing to the worker thread, so a caller
                # mutating the mapping mid-call cannot change what is packed.
                lambda: client.infer(dict(inputs)),
                self._infer_timeout_s,
                "OpenPI inference",
            )
        except TimeoutError:
            # The abandoned call may have left a half-read response on the
            # socket, so the connection cannot be trusted again.
            self.close()
            raise

    def close(self) -> None:
        """Close the underlying connection. Idempotent."""
        if self._closed:
            return
        self._closed = True
        client, self._client = self._client, None
        if client is not None:
            _close_client(client)

    def _open_client(self) -> Any:
        if self._closed or self._client is None:
            raise RuntimeError("BoundedOpenPIClient is closed")
        return self._client


__all__ = ["BoundedOpenPIClient"]
