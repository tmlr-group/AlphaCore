"""Compatibility import for alphacore.memory.mem0_adapter."""

import sys
from typing import TYPE_CHECKING

from alphacore.memory import mem0_adapter as _implementation

if TYPE_CHECKING:
    from alphacore.memory.mem0_adapter import *  # noqa: F403

sys.modules[__name__] = _implementation
