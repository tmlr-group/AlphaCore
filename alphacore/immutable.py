"""Compatibility import for alphacore.readonly_mapping."""

import sys
from typing import TYPE_CHECKING

from alphacore import readonly_mapping as _implementation

if TYPE_CHECKING:
    from alphacore.readonly_mapping import *  # noqa: F403

sys.modules[__name__] = _implementation
