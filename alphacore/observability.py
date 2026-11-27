"""Compatibility import for alphacore.trace_encoding."""

import sys
from typing import TYPE_CHECKING

from alphacore import trace_encoding as _implementation

if TYPE_CHECKING:
    from alphacore.trace_encoding import *  # noqa: F403

sys.modules[__name__] = _implementation
