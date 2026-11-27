"""Bounded descriptor-based reads and atomic writes for caller-owned files."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
import uuid
from io import FileIO
from pathlib import Path
from weakref import WeakSet


def sync_directory(directory: Path) -> None:
    """Sync a caller-owned directory after publishing its completed files."""
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_content(staged: Path, destination: Path, *, digest: str) -> None:
    """Publish closed, synced private content without replacing another writer.

    The caller derives the address from the bytes it staged and owns both paths.
    Only an already occupied address needs a content check; a fresh publication
    reuses the completed staging inode without a second scan.
    """
    try:
        os.link(staged, destination)
    except FileExistsError:
        if not stat.S_ISREG(destination.lstat().st_mode):
            raise ValueError("existing content must be a regular file")
        destination.chmod(0o600)
        actual = hashlib.sha256()
        with destination.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                actual.update(chunk)
        if actual.hexdigest() != digest:
            raise ValueError(f"existing content differs from its address {digest}")
    else:
        sync_directory(destination.parent)


def _open_directory(path: Path) -> int:
    """Walk an already authorized path without resolving substituted symlinks."""
    absolute = Path(os.path.abspath(path))
    directory = os.open(absolute.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in absolute.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        return directory
    except BaseException:
        os.close(directory)
        raise


def read_bytes(root: Path, name: str, *, limit: int) -> bytes:
    """Read a bounded relative regular file without following any symlink."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    relative = Path(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("artifact reference is not a relative file")
    directory = _open_directory(root)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                raise ValueError(f"artifact must be a regular file no larger than {limit} bytes")
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError("artifact exceeds size limit")
            return data
    finally:
        os.close(directory)


def atomic_json(path: Path, value: object) -> None:
    """Persist finite JSON using a unique private file and atomic replacement.

    The parent must already exist. Paths must be canonicalized by their owner
    before granting access; this operation refuses substituted ancestor links.
    Directory-fsync failures remain visible even after replacement: an exception
    is not proof that the new record never became visible. This operation does
    not provide an application transaction or compare-and-swap semantics.
    """
    encoded = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    atomic_bytes(path, encoded)


def atomic_bytes(path: Path, content: bytes) -> None:
    """Atomically replace private bytes while refusing substituted ancestor links."""
    if not isinstance(content, bytes):
        raise TypeError("atomic content must be bytes")
    path = Path(path)
    if not path.name or path.name in {".", ".."}:
        raise ValueError("target must be a file path")
    directory = _open_directory(path.parent)
    temporary = f".{path.name}.{uuid.uuid4().hex}.tmp"
    created = False
    try:
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        created = True
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        created = False
        os.fsync(directory)
    finally:
        try:
            if created:
                os.unlink(temporary, dir_fd=directory)
        finally:
            os.close(directory)


class LeaseBusyError(RuntimeError):
    """Another live owner holds the selected mutation lease."""


class LeaseUnsupportedError(RuntimeError):
    """The host cannot enforce the requested exclusive file lease."""


_lease_mutex = threading.RLock()
_live_leases: WeakSet[FileLease] = WeakSet()


class FileLease:
    """Exclusive local-filesystem mutation ownership, independent of run status.

    All writers must acquire the same persistent lock pathname. The caller owns
    its parent directory and must not remove or replace the file while any
    writer is active. Advisory locking does not prevent an unrelated process
    from ignoring this protocol, and is not distributed or network-filesystem
    coordination. Releasing a lease says nothing about external-job cleanup.
    """

    def __init__(self, stream: FileIO) -> None:
        self._stream: FileIO | None = stream

    @classmethod
    def acquire(cls, path: Path) -> FileLease:
        """Acquire without waiting; reject symlinks and nonregular lock files.

        The parent must already exist. The descriptor is not inherited across
        exec; fork children discard it without unlocking their parent's lease.
        """
        try:
            import fcntl
        except ImportError as exc:
            raise LeaseUnsupportedError("file leases require POSIX flock") from exc
        if not all(hasattr(os, name) for name in ("O_NOFOLLOW", "O_DIRECTORY")):
            raise LeaseUnsupportedError("file leases require no-follow directory access")
        path = Path(path)
        if not path.name or path.name in {".", ".."}:
            raise ValueError("lease target must be a file path")
        # Serialize descriptor creation/registration with fork's before hook.
        with _lease_mutex:
            directory = _open_directory(path.parent)
            try:
                fd = os.open(
                    path.name,
                    os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                    0o600,
                    dir_fd=directory,
                )
                stream = FileIO(fd, mode="r+", closefd=True)
                try:
                    info = os.fstat(fd)
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError("lease target must be a regular file")
                    os.set_inheritable(fd, False)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError as exc:
                        raise LeaseBusyError("another owner holds the file lease") from exc
                    current = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                    if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                        raise OSError("lease pathname changed during acquisition")
                    lease = cls(stream)
                    _live_leases.add(lease)
                    return lease
                except BaseException:
                    stream.close()
                    raise
            finally:
                os.close(directory)

    @property
    def closed(self) -> bool:
        return self._stream is None

    def close(self) -> None:
        """Release once without unlinking the shared lock file."""
        with _lease_mutex:
            self._close_descriptor()
            _live_leases.discard(self)

    def _close_descriptor(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def __enter__(self) -> FileLease:
        if self.closed:
            raise RuntimeError("file lease is closed")
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def _discard_inherited_leases() -> None:
    try:
        for lease in list(_live_leases):
            # close(), without LOCK_UN, drops only the child's descriptor.
            lease._close_descriptor()
        _live_leases.clear()
    finally:
        _lease_mutex.release()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(
        before=_lease_mutex.acquire,
        after_in_parent=_lease_mutex.release,
        after_in_child=_discard_inherited_leases,
    )
