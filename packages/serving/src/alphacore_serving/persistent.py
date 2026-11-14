"""Durable single-controller receipts and restart-safe local process ownership."""

import asyncio
import fcntl
import json
import os
import stat
import subprocess
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path

import psutil

from .backends import ProcessResource
from .pool import ModelIdentity, Replica

SCHEMA = "alphacore-serving-journal.v1"


def private_directory(path):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("serving journal paths must be absolute")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("serving journal must be an owned private directory")
    return path.resolve()


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_record(path, value):
    pending = path.with_name(f".{uuid.uuid4().hex}.pending")
    descriptor = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
        sync_directory(path.parent)
    finally:
        pending.unlink(missing_ok=True)


def read_record(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor) as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
            or info.st_size > 1024 * 1024
        ):
            raise ValueError("invalid private serving receipt")
        return json.load(stream)


def lock_file(path, *, blocking=False):
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        os.close(descriptor)
        raise ValueError("invalid serving ownership lock")
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


class SupervisedProcessResource:
    """A durable supervisor keeps the engine leader unreaped across controller death.

    The private directory is unique per allocation. Recovery requests stop through
    durable intent, never through a PID or process-name signal. A lost supervisor
    retains a failed receipt rather than claiming that an unknown family is gone.
    """

    def __init__(self, directory, argv, *, log_path, cwd=None, env=None, stop_seconds=10):
        resource = ProcessResource(
            argv, log_path=log_path, cwd=cwd, env=env, stop_seconds=stop_seconds
        )
        self.directory = Path(directory)
        self.spec = {
            "argv": list(resource.argv),
            "log_path": str(Path(log_path).absolute()),
            "cwd": None if cwd is None else str(Path(cwd).absolute()),
            "env": resource.env,
            "stop_seconds": resource.stop_seconds,
        }
        self._launcher = None

    def prepare(self):
        if self.directory.exists():
            raise ValueError("supervised allocation requires a fresh receipt directory")
        self.directory = private_directory(self.directory)
        write_record(
            self.directory / "launch.json",
            {"schema": SCHEMA, "spec": self.spec, "boot_time": psutil.boot_time()},
        )
        sync_directory(self.directory.parent)

    @classmethod
    def restore(cls, directory):
        directory = private_directory(directory)
        receipt = read_record(directory / "launch.json")
        if receipt.get("schema") != SCHEMA:
            raise ValueError("unknown serving allocation schema")
        spec = receipt["spec"]
        return cls(directory, **spec)

    async def allocate(self):
        if self._launcher is not None:
            raise ValueError("supervised allocation already launched")
        if (self.directory / "status.json").exists():
            raise ValueError("supervised allocation already attempted; use a fresh receipt")
        receipt = read_record(self.directory / "launch.json")
        if receipt["spec"] != self.spec or (self.directory / "stop.json").exists():
            raise ValueError("supervised launch differs from its durable intent or was stopped")
        # No await between spawn and retaining its handle; cancellation cannot
        # create an unrecorded supervisor. Engine launch is gated by launch.lock.
        self._launcher = subprocess.Popen(
            [sys.executable, "-m", "alphacore_serving._supervisor", str(self.directory)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = self.directory / "status.json"
            if status.exists():
                value = read_record(status)
                if value["state"] == "running":
                    return
                if value["state"] != "starting":
                    raise RuntimeError(f"supervised allocation failed: {value['state']}")
            if self._launcher.poll() is not None:
                raise RuntimeError("supervisor exited before publishing its ownership receipt")
            await asyncio.sleep(0.02)
        raise TimeoutError("supervisor did not publish its ownership receipt")

    async def release(self):
        write_record(self.directory / "stop.json", {"schema": SCHEMA, "desired": "stopped"})
        deadline = time.monotonic() + self.spec["stop_seconds"] + 10
        while True:
            try:
                descriptor = lock_file(self.directory / "launch.lock")
            except BlockingIOError:
                descriptor = None
            if descriptor is not None:
                try:
                    status_path = self.directory / "status.json"
                    status = read_record(status_path) if status_path.exists() else None
                    if status is not None and status["state"] != "released":
                        launch = read_record(self.directory / "launch.json")
                        if launch["boot_time"] == psutil.boot_time():
                            raise RuntimeError(
                                "supervisor ownership lost; receipt retained, no PID adoption"
                            )
                    # Stop intent + lock closes the before-launch race. A late
                    # supervisor must observe stop.json before allocating anything.
                    if status is None or status["state"] != "released":
                        write_record(
                            status_path, {"state": "released", "reason": "before-launch-or-reboot"}
                        )
                finally:
                    os.close(descriptor)
                if self._launcher is not None:
                    # Free the lock first: a late supervisor must acquire it to
                    # observe the durable stop intent and exit without allocation.
                    await asyncio.to_thread(self._launcher.wait, 5)
                return
            if time.monotonic() >= deadline:
                raise TimeoutError("supervisor cleanup not confirmed; receipt retained")
            await asyncio.sleep(0.02)


class Journal:
    """Exclusive controller authority; active requests are never replayed on restart."""

    def __init__(self, directory):
        self.directory = private_directory(directory)
        self.resources = private_directory(self.directory / "resources")
        try:
            self._lock = lock_file(self.directory / "controller.lock")
        except BlockingIOError as exc:
            raise RuntimeError("another controller owns this serving journal") from exc
        try:
            path = self.directory / "registry.json"
            if path.exists():
                receipt = read_record(path)
                if receipt.get("schema") != SCHEMA:
                    raise ValueError("unknown serving journal schema")
                self.entries = receipt["replicas"]
            else:
                self.entries = {}
                self.save()
        except BaseException:
            os.close(self._lock)
            raise

    def save(self, entries=None):
        if self._lock is None:
            raise RuntimeError("serving journal is closed")
        entries = self.entries if entries is None else entries
        write_record(self.directory / "registry.json", {"schema": SCHEMA, "replicas": entries})
        self.entries = entries

    def add(self, replica, resource):
        if self._lock is None:
            raise RuntimeError("serving journal is closed")
        if not isinstance(resource, SupervisedProcessResource):
            raise ValueError("durable controllers require SupervisedProcessResource allocations")
        if resource.directory.parent.resolve() != self.resources:
            raise ValueError("resource receipts must belong to this controller journal")
        resource.prepare()
        entries = dict(self.entries)
        entries[replica.name] = {
            "replica": asdict(replica),
            "resource": resource.directory.name,
            "state": "loading",
        }
        self.save(entries)

    def transition(self, name, state):
        entries = dict(self.entries)
        entries[name] = {**entries[name], "state": state}
        self.save(entries)

    def remove(self, name):
        entries = dict(self.entries)
        del entries[name]
        self.save(entries)

    def restore(self):
        restored = []
        for name, entry in self.entries.items():
            resource_name = entry["resource"]
            if Path(resource_name).name != resource_name or resource_name in {"", ".", ".."}:
                raise ValueError("invalid durable resource identity")
            values = dict(entry["replica"])
            values["identity"] = ModelIdentity(**values["identity"])
            values.update(state="loading", active=0)
            replica = Replica(**values)
            if replica.name != name:
                raise ValueError("durable replica identity mismatch")
            restored.append(
                (replica, SupervisedProcessResource.restore(self.resources / resource_name))
            )
        return restored

    def close(self):
        if self.entries:
            raise RuntimeError("reconcile owned resources before closing the journal")
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None
