"""Compatibility import for alphacore.storage.sqlite_snapshot."""

import sys
from typing import TYPE_CHECKING

from alphacore.storage import sqlite_snapshot as _implementation

if TYPE_CHECKING:
    from alphacore.storage.sqlite_snapshot import *  # noqa: F403

sys.modules[__name__] = _implementation
