"""Public file-storage API with filesystem implementations in ``files``."""

from . import files
from .files import (
    FileLease,
    LeaseBusyError,
    LeaseUnsupportedError,
    atomic_bytes,
    atomic_json,
    publish_content,
    read_bytes,
    sync_directory,
)

__all__ = [
    "FileLease",
    "LeaseBusyError",
    "LeaseUnsupportedError",
    "atomic_bytes",
    "atomic_json",
    "publish_content",
    "read_bytes",
    "sync_directory",
]


def __getattr__(name):
    return getattr(files, name)
