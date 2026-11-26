"""Owned process records and cleanup, independent of any execution policy.

Callers supply the record schema they own. A record authorizes only an exact
PID and creation time; names, process groups and executable paths are not proof
of ownership. Sandboxing and resource-limit decisions remain with the caller.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
import uuid
from pathlib import Path

import psutil

_RECORD_NAME = re.compile(r"^[0-9a-f]{32}\.json$")


class OwnedProcessError(RuntimeError):
    """An owned process or its private registry could not be verified or released."""


def control_directory(
    path: Path, *, create: bool, error_type: type[RuntimeError] = OwnedProcessError
) -> Path | None:
    """Validate an owner-only registry directory without following a symlink."""
    path = Path(path)
    if not path.is_absolute():
        raise error_type("Process registry must have an absolute private path")
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    try:
        status = path.lstat()
    except FileNotFoundError:
        if not create:
            return None
        raise
    if (
        not stat.S_ISDIR(status.st_mode)
        or status.st_uid != os.getuid()
        or stat.S_IMODE(status.st_mode) & 0o077
    ):
        raise error_type("Process registry must be an owned private directory")
    return path.resolve(strict=True)


def sync_directory(path: Path) -> None:
    """Persist directory entry changes after atomic record replacement or removal."""
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def register_process(control_root: Path, process: psutil.Process, *, schema: str) -> Path:
    """Atomically record a captured process identity before untrusted work begins.

    If directory synchronization fails after publication, the record remains
    available to recovery and the synchronization error is propagated.
    """
    if not isinstance(schema, str) or not schema:
        raise ValueError("Process record schema must be a nonempty string")
    record = {"schema": schema, "pid": process.pid, "created": process.create_time()}
    token = uuid.uuid4().hex
    pending = control_root / ("." + token + ".pending")
    destination = control_root / (token + ".json")
    descriptor = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, destination)
    except BaseException:
        pending.unlink(missing_ok=True)
        raise
    sync_directory(control_root)
    return destination


def read_process_record(
    path: Path, *, schema: str, error_type: type[RuntimeError] = OwnedProcessError
) -> dict:
    """Read a bounded, regular, singly linked record owned by the current user."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(descriptor, "r") as stream:
            status = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(status.st_mode)
                or status.st_uid != os.getuid()
                or stat.S_IMODE(status.st_mode) & 0o077
                or status.st_nlink != 1
                or status.st_size > 4096
            ):
                raise error_type("Unsafe process registry record")
            record = json.load(stream)
    except (OSError, ValueError) as exc:
        raise error_type("Cannot read process registry record") from exc
    if (
        not isinstance(record, dict)
        or set(record) != {"schema", "pid", "created"}
        or record["schema"] != schema
        or type(record["pid"]) is not int
        or record["pid"] <= 1
        or type(record["created"]) not in (int, float)
        or not math.isfinite(record["created"])
        or record["created"] <= 0
    ):
        raise error_type("Invalid process registry identity")
    return record


def stop_process(
    process: psutil.Process, *, error_type: type[RuntimeError] = OwnedProcessError
) -> None:
    """Kill captured instances and descendants; psutil checks identity on signaling."""
    try:
        processes = [*reversed(process.children(recursive=True)), process]
    except psutil.NoSuchProcess:
        return
    for owned in processes:
        try:
            owned.kill()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(processes, timeout=5)
    if any(p.is_running() and p.status() != psutil.STATUS_ZOMBIE for p in alive):
        raise error_type("An owned process did not stop")


def cleanup_processes(
    control_root: Path, *, schema: str, error_type: type[RuntimeError] = OwnedProcessError
) -> dict:
    """Release exact registered identities, including children that call setsid()."""
    root = control_directory(control_root, create=False, error_type=error_type)
    if root is None:
        return {"records_removed": 0, "terminated_pids": []}
    removed, terminated = 0, []
    protected = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    for path in sorted(root.iterdir()):
        if not _RECORD_NAME.fullmatch(path.name):
            continue
        record = read_process_record(path, schema=schema, error_type=error_type)
        if record["pid"] in protected:
            raise error_type("Process record targets its cleanup controller")
        try:
            process = psutil.Process(record["pid"])
            if process.create_time() == record["created"]:
                stop_process(process, error_type=error_type)
                terminated.append(process.pid)
        except psutil.NoSuchProcess:
            pass
        path.unlink()
        removed += 1
    sync_directory(root)
    return {"records_removed": removed, "terminated_pids": terminated}
