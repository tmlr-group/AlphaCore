"""Shell-free local workspace operations; no isolation or evaluation policy."""

import os
import shutil
import shlex
import subprocess
import tempfile
import time
import uuid
from collections.abc import Sequence
from pathlib import Path

from dataclasses import dataclass


@dataclass(frozen=True)
class LocalProcessResult:
    """Captured process output and elapsed wall time."""

    exit_code: int
    stdout: str
    stderr: str
    wall_time_sec: float


_UNSAFE_SHELL_TOKENS = (";", "|", "&", "\n", "`", "$(")


def _command_argv(command: str | Sequence[str]) -> list[str]:
    if isinstance(command, str):
        if any(token in command for token in _UNSAFE_SHELL_TOKENS):
            raise ValueError("Unsafe shell metacharacter rejected; pass command as argv list")
        return shlex.split(command)
    return [str(part) for part in command]


def _safe_child(base: Path, rel: str) -> Path:
    if os.path.isabs(rel):
        raise ValueError(f"Path traversal rejected: absolute path {rel!r}")
    base = base.resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"Path traversal rejected: {rel!r} escapes {base}")
    return target


class LocalWorkspace:
    """Caller-owned local work directory, without a sandbox security guarantee."""

    def __init__(
        self, workdir: str | None = None, *, temp_prefix: str = "alphacore_local_"
    ) -> None:
        self._id = str(uuid.uuid4())
        if workdir is not None:
            self._workdir = Path(workdir)
            self._workdir.mkdir(parents=True, exist_ok=True)
            self._owns_workdir = False
        else:
            self._workdir = Path(tempfile.mkdtemp(prefix=temp_prefix))
            self._owns_workdir = True

    @property
    def session_id(self) -> str:
        return self._id

    def execute(self, command: str | Sequence[str]) -> LocalProcessResult:
        """Execute a command locally without invoking a shell.

        Prefer passing argv as a sequence. String commands are accepted only for
        simple shell-free invocations and are split with shlex.
        """
        start = time.monotonic()
        argv = _command_argv(command)
        proc = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            cwd=str(self._workdir),
        )
        elapsed = time.monotonic() - start
        return LocalProcessResult(
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            wall_time_sec=elapsed,
        )

    def upload(self, filename: str, content: bytes) -> None:
        """Write *content* to a file inside the working directory."""
        dest = _safe_child(self._workdir, filename)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)

    def download(self, filename: str) -> bytes:
        """Read a file from the working directory."""
        src = _safe_child(self._workdir, filename)
        return src.read_bytes()

    def close(self) -> None:
        """Remove the working directory if we created it."""
        if self._owns_workdir and self._workdir.exists():
            shutil.rmtree(self._workdir, ignore_errors=True)
