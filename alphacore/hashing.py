"""Content hashing shared by model verification and evaluation artifacts."""

import hashlib
from collections.abc import Callable
from pathlib import Path


def file_sha256(path: Path, *, check: Callable[[], None] | None = None) -> str:
    """Hash a file in 1 MiB chunks, preserving ordinary file-open errors.

    Symlinks retain Path.open semantics. This is a content checksum, not an
    authorization check or a promise that another reader sees the same snapshot.
    An optional caller check runs before opening, before each bounded read, and
    after EOF. Its exceptions propagate and close the reader. This supports
    cooperative cancellation; it cannot interrupt a blocked filesystem read.
    """
    digest = hashlib.sha256()
    if check is not None:
        check()
    with path.open("rb") as handle:
        while True:
            if check is not None:
                check()
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    if check is not None:
        check()
    return digest.hexdigest()
