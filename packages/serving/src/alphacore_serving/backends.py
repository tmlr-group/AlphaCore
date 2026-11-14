"""Opt-in local process allocation for operator-selected OpenAI-compatible engines."""

import asyncio
import math
import os
import signal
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
        if not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError("explicit nonempty engine argv is required")
        if not math.isfinite(stop_seconds) or stop_seconds <= 0:
            raise ValueError("stop_seconds must be positive")
        self.argv = tuple(argv)
        self.log_path = Path(log_path)
        self.cwd = cwd
        self.env = None if env is None else dict(env)
        self.stop_seconds = stop_seconds
        self.process: asyncio.subprocess.Process | None = None
        self._log = None

    async def allocate(self):
        if self.process is not None:
            raise ValueError("process resource already allocated")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = self.log_path.open("xb")
        creation = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *self.argv,
                cwd=self.cwd,
                env=self.env,
                stdout=self._log,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        )
        try:
            self.process = await asyncio.shield(creation)
        except asyncio.CancelledError:
            # Cancellation must not lose a process created before the coroutine returned.
            self.process = await creation
            raise
        except BaseException:
            self._log.close()
            self._log = None
            raise

    async def release(self):
        process = self.process
        try:
            if process is not None:
                # The process may have exited while descendants still hold resources.
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(process.wait(), self.stop_seconds)
                except asyncio.TimeoutError:
                    pass
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
                self.process = None
        finally:
            if self._log is not None:
                self._log.close()
                self._log = None
