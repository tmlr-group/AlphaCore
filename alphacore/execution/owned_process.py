"""Run a file-backed child while retaining exclusive process-group ownership."""

from __future__ import annotations

import errno
import math
import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from typing import IO

PROCESS_GROUP_API_VERSION = 3


class ProcessGroupCleanupError(RuntimeError):
    """The owned child or its process group could not be settled safely."""


class _OwnershipLost(ProcessGroupCleanupError):
    pass


def _bound(name: str, value: float | None, *, optional: bool = False, positive: bool = False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError(f"{name} must be finite and {'positive' if positive else 'nonnegative'}")
    return float(value)


def _stream(name: str, value):
    if value is None or value == subprocess.DEVNULL:
        return
    if name == "stderr" and value == subprocess.STDOUT:
        return
    if value == subprocess.PIPE:
        raise ValueError("run_process_group requires inherited or file-backed streams, not PIPE")
    descriptor = value if isinstance(value, int) else value.fileno()
    if isinstance(descriptor, bool) or not isinstance(descriptor, int) or descriptor < 0:
        raise ValueError(f"{name} must be an open file or file descriptor")
    os.fstat(descriptor)


class ChildExitObserver:
    """Observe one exclusively owned child without reaping it.

    Create before spawning when possible, then call ``attach(pid)`` with the
    unreaped child. ``wait(timeout, args)`` returns on exit or raises
    ``subprocess.TimeoutExpired``; a zero timeout provides a nonblocking probe.
    Exit status remains available to the sole reaper after group settlement.
    Linux uses waitid/WNOWAIT and macOS can use kqueue/NOTE_EXIT. The caller
    closes this observer and retains responsibility for child/group cleanup.
    Custom SIGCHLD reapers and concurrent waitpid calls are unsupported.
    """

    def __init__(self):
        self.pid = None
        self.exited = False
        self.lost = False
        self.queue = None
        if sys.platform not in {"linux", "darwin"}:
            raise ValueError("Owned process groups require Linux or macOS")
        self.waitid = getattr(os, "waitid", None)
        if not callable(self.waitid):
            if sys.platform != "darwin" or not hasattr(select, "kqueue"):
                raise ValueError("A nonreaping child-exit observer is unavailable")
            # Python 3.10 on macOS lacks os.waitid. Allocate before spawning.
            self.queue = select.kqueue()

    def attach(self, pid: int):
        self.pid = pid
        if self.queue is not None:
            event = select.kevent(
                pid,
                filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                fflags=select.KQ_NOTE_EXIT,
            )
            try:
                self._events(self.queue.control([event], 1, 0))
            except ProcessLookupError:
                # Darwin hides an exited but unreaped child from this lookup.
                # This is safe only because this owner has never reaped it.
                self.exited = True

    def _events(self, events):
        for event in events:
            if event.ident != self.pid:
                raise RuntimeError("Unexpected process observer event")
            if event.flags & select.KQ_EV_ERROR:
                if event.data != errno.ESRCH:
                    raise OSError(event.data, "Unable to observe owned child")
                self.exited = True
            elif event.fflags & select.KQ_NOTE_EXIT:
                self.exited = True
            else:
                raise RuntimeError("Unexpected process observer condition")

    def wait(self, timeout: float | None, args, cancelled=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.exited:
            if cancelled is not None and cancelled():
                raise InterruptedError("Owned process execution cancelled")
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if self.queue is not None:
                self._events(
                    self.queue.control(
                        None, 1, min(0.05, remaining) if remaining is not None else 0.05
                    )
                )
            else:
                try:
                    status = self.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
                except ChildProcessError as error:
                    self.lost = True
                    raise _OwnershipLost("Another reaper consumed the owned child") from error
                if status is not None and status.si_pid:
                    if status.si_pid != self.pid:
                        raise RuntimeError("Unexpected waitid child identity")
                    self.exited = True
            if self.exited:
                return
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(args, timeout)
            if self.queue is None:
                time.sleep(0.01 if remaining is None else min(0.01, remaining))

    def close(self):
        if self.queue is not None:
            self.queue.close()


def _kill_reap_and_confirm(process, cleanup_timeout):
    signal_error = None
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as error:
        # A Darwin group containing only the unreaped zombie can return EPERM.
        # Do not infer cleanup from that error: require absence after reaping.
        signal_error = error
    deadline = time.monotonic() + cleanup_timeout
    returncode = process.wait(timeout=max(0.0, deadline - time.monotonic()))
    # No signal may follow this wait. PID/PGID reuse can now cause a conservative
    # failure, but can never cause an unrelated process group to be killed.
    while True:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        except OSError as error:
            signal_error = error
        if time.monotonic() >= deadline:
            raise ProcessGroupCleanupError(
                "Owned process group absence could not be confirmed"
            ) from signal_error
        time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
    return returncode


def _group_is_quiescent(group: int, timeout: float) -> bool:
    """Check for absence or a known zombie-only group during owned grace."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        pass  # Darwin can report EPERM for an unreaped zombie-only group.

    try:
        snapshot = subprocess.run(
            ["/bin/ps", "-axo", "pgid=,stat="],
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return False

    states = []
    for line in snapshot.stdout.splitlines():
        fields = line.split()
        if len(fields) != 2 or not fields[0].isdigit():
            return False
        if fields[0] == str(group):
            states.append(fields[1])
    return bool(states) and all(state.startswith("Z") for state in states)


def _terminate_group_and_wait(process, observer, grace):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except PermissionError:
        if sys.platform != "darwin":
            raise
        # Retain ownership and let final settlement establish absence.
    deadline = time.monotonic() + grace
    try:
        observer.wait(grace, process.args)
    except subprocess.TimeoutExpired:
        return

    # Leader exit does not make descendants expendable. Only stop waiting
    # early with positive evidence, while the unreaped leader still pins PGID.
    while (remaining := deadline - time.monotonic()) > 0:
        if _group_is_quiescent(process.pid, min(0.1, remaining)):
            return
        time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))


def _settle(process, observer, terminate_grace, cleanup_timeout, terminate_group):
    if observer.lost or process.returncode is not None:
        raise _OwnershipLost("Cannot signal a child after ownership was lost or it was reaped")
    observation_error = None
    try:
        if terminate_grace and terminate_group:
            _terminate_group_and_wait(process, observer, terminate_grace)
        elif terminate_grace and not observer.exited:
            # Popen.terminate/kill/send_signal call poll(), which may reap. Raw
            # signalling is safe here because the sole owner still holds the PID.
            try:
                os.kill(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                observer.wait(terminate_grace, process.args)
            except subprocess.TimeoutExpired:
                pass
    except _OwnershipLost:
        raise
    except BaseException as error:
        observation_error = error
    finally:
        # A one-shot interruption anywhere in the leader grace phase must still
        # settle the group. Lost reaper ownership forbids further signalling.
        if not observer.lost:
            returncode = _kill_reap_and_confirm(process, cleanup_timeout)
    if observation_error is not None:
        raise ProcessGroupCleanupError(
            "Owned process exit observation failed during cleanup"
        ) from observation_error
    return returncode


def run_process_group(
    args: Sequence[str | os.PathLike],
    *,
    timeout: float | None = None,
    terminate_grace: float = 0.1,
    cleanup_timeout: float = 10.0,
    terminate_group: bool = False,
    on_spawn: Callable[[int], None] | None = None,
    on_exit: Callable[[], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    cwd: str | os.PathLike | None = None,
    env: Mapping[str, str] | None = None,
    stdin: IO | int | None = None,
    stdout: IO | int | None = None,
    stderr: IO | int | None = None,
) -> subprocess.CompletedProcess:
    """Wait and settle one owned process group without exposing its Popen.

    ``cancelled`` is polled while waiting. A true result raises InterruptedError
    after owned cleanup, using the same settlement path as a timeout.

    The child starts a new session. ``on_spawn(pid)`` may record its identity.
    ``on_exit()`` runs after observing the leader's exit and before settlement.
    It is not called if the operation times out or is cancelled. Callbacks must
    not reap the child. This function must be the sole child reaper; custom
    SIGCHLD handlers and concurrent waitpid calls are unsupported. PIPE capture
    is not supported: callers own their log files. Detached descendants require
    their separate owner/cleanup protocol.

    ``timeout`` starts after the callback, as with Popen.wait after recording
    process metadata. By default, normal/nonzero exits skip termination grace.
    On timeout or callback failure, TERM goes to a live leader, allowing its
    cleanup for at most ``terminate_grace`` seconds. With ``terminate_group=True``
    and positive grace, TERM goes to the entire group even if the leader has
    already exited. Grace can end early when the group has no live members.
    KILL then goes to the entire still-owned group.
    Cleanup/reaping/absence checks have an additional ``cleanup_timeout`` bound.
    No signal is sent after reaping. The original error is reraised after clean
    settlement; a cleanup failure is raised with the original error chained.
    """
    timeout = _bound("timeout", timeout, optional=True)
    terminate_grace = _bound("terminate_grace", terminate_grace)
    cleanup_timeout = _bound("cleanup_timeout", cleanup_timeout, positive=True)
    if not isinstance(terminate_group, bool):
        raise ValueError("terminate_group must be a bool")
    if isinstance(args, (str, bytes)) or not args:
        raise ValueError("args must be a nonempty argv sequence")
    command = [os.fspath(value) for value in args]
    if on_spawn is not None and not callable(on_spawn):
        raise ValueError("on_spawn must be callable")
    if on_exit is not None and not callable(on_exit):
        raise ValueError("on_exit must be callable")
    for name, value in (("stdin", stdin), ("stdout", stdout), ("stderr", stderr)):
        _stream(name, value)
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise ValueError("Owned child execution requires the default SIGCHLD disposition")
    if cancelled is not None and not callable(cancelled):
        raise ValueError("cancelled must be callable")
    if cancelled is not None and cancelled():
        raise InterruptedError("Owned process execution cancelled")
    observer = ChildExitObserver()
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
        )
        operation_error = None
        try:
            observer.attach(process.pid)
            if on_spawn is not None:
                on_spawn(process.pid)
            observer.wait(timeout, command, cancelled)
            if on_exit is not None:
                on_exit()
        except BaseException as error:
            operation_error = error
        try:
            returncode = _settle(
                process, observer, terminate_grace, cleanup_timeout, terminate_group
            )
        except BaseException as error:
            failure = ProcessGroupCleanupError(
                f"Unable to settle owned process group {process.pid}: {error}"
            )
            if operation_error is not None:
                raise failure from operation_error
            raise failure from error
        if operation_error is not None:
            raise operation_error
        return subprocess.CompletedProcess(command, returncode, None, None)
    finally:
        observer.close()
