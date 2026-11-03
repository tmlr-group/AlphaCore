"""Bounded descriptor-based reads and atomic writes for caller-owned files."""

from __future__ import annotations

import json
import os
import stat
import uuid
from pathlib import Path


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
    path = Path(path)
    if not path.name or path.name in {".", ".."}:
        raise ValueError("target must be a file path")
    encoded = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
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
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(encoded)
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
