"""Compatibility import for alphacore.storage.hashing."""

import sys
from typing import TYPE_CHECKING

from alphacore.storage import hashing as _implementation

if TYPE_CHECKING:
    from alphacore.storage.hashing import *  # noqa: F403

sys.modules[__name__] = _implementation
