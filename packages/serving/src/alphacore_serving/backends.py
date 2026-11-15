"""Opt-in local process allocation for operator-selected OpenAI-compatible engines."""

import asyncio
import math
import os
import select
import signal
import subprocess
import time
from pathlib import Path


class ProcessResource:
    """Own exactly the process group started here; never kill an external endpoint.

    The operator supplies an argv list (no shell), environment and log location.
    Restart adoption is deliberately unsupported: retain this owner until release.
    Engine weights, device placement and internal scheduler remain engine settings.
    """

    def __init__(
        self,
        argv: list[str],
        *,
        log_path: Path,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        stop_seconds: float = 10,
    ):
        if os.name != "posix":
            raise ValueError("local process groups require a POSIX host")
        if not hasattr(select, "kqueue") and not hasattr(os, "waitid"):
            raise ValueError("local process groups require a non-reaping exit observer")
        if not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError("explicit nonempty engine argv is required")
        if not math.isfinite(stop_seconds) or stop_seconds <= 0:
            raise ValueError("stop_seconds must be positive")
        self.argv = tuple(argv)
        self.log_path = Path(log_path)
        self.cwd = cwd
        self.env = None if env is None else dict(env)
        self.stop_seconds = stop_seconds
        self.process: subprocess.Popen | None = None
        self._cleanup: asyncio.Task | None = None

    async def allocate(self):
        if self.process is not None:
            raise ValueError("process resource already allocated")
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
            raise ValueError("local process ownership requires the default SIGCHLD disposition")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        # Popen does not register an asyncio child watcher. Only this resource
        # may reap the leader, and it does so after the final group signal.
        with self.log_path.open("xb") as log:
            self.process = subprocess.Popen(
                self.argv,
                cwd=self.cwd,
                env=self.env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

    async def release(self):
        process = self.process
        if process is None:
            return
        if self._cleanup is None:
            self._cleanup = asyncio.create_task(self._stop(process))
        await asyncio.shield(self._cleanup)

    async def _stop(self, process: subprocess.Popen):
        try:
            await asyncio.to_thread(self._stop_group, process)
            self.process = None
        finally:
            self._cleanup = None

    def _stop_group(self, process: subprocess.Popen):
        if process.returncode is not None:
            raise RuntimeError("cannot signal a reaped engine process group")
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            # Darwin may reject a group signal to an exited, unreaped leader.
            # Check the final signal after the grace period.
            pass
        _wait_for_group_leader(process.pid, self.stop_seconds)
        signal_error = None
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError as error:
            signal_error = error
        process.wait(timeout=self.stop_seconds)
        if signal_error is not None:
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                pass
            raise signal_error


def _wait_for_group_leader(pid: int, timeout: float):
    """Wait for engine exit without releasing its process-group identity."""
    if hasattr(select, "kqueue"):
        queue = select.kqueue()
        try:
            event = select.kevent(
                pid,
                filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                fflags=select.KQ_NOTE_EXIT,
            )
            try:
                queue.control([event], 1, timeout)
            except ProcessLookupError:
                # An unreaped Darwin zombie is invisible to kqueue registration.
                pass
        finally:
            queue.close()
        return

    deadline = time.monotonic() + timeout
    while not os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT | os.WNOHANG):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.01, remaining))
