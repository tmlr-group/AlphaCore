"""Compatibility import for alphacore.memory.backend_registry."""

import sys
from typing import TYPE_CHECKING

from alphacore.memory import backend_registry as _implementation

if TYPE_CHECKING:
    from alphacore.memory.backend_registry import *  # noqa: F403

sys.modules[__name__] = _implementation
