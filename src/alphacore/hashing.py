"""Content hashing shared by model verification and evaluation artifacts."""

import hashlib
from pathlib import Path


def file_sha256(path: Path) -> str:
    """Hash a file in 1 MiB chunks, preserving ordinary file-open errors.

    Symlinks retain Path.open semantics. This is a content checksum, not an
    authorization check or a promise that another reader sees the same snapshot.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
