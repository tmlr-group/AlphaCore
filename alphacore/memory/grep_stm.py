"""Compatibility import for alphacore.memory.lexical_search."""

import sys
from typing import TYPE_CHECKING

from alphacore.memory import lexical_search as _implementation

if TYPE_CHECKING:
    from alphacore.memory.lexical_search import *  # noqa: F403

sys.modules[__name__] = _implementation
