"""Compatibility import for alphacore.generation.profile_policy."""

import sys
from typing import TYPE_CHECKING

from alphacore.generation import profile_policy as _implementation

if TYPE_CHECKING:
    from alphacore.generation.profile_policy import *  # noqa: F403

sys.modules[__name__] = _implementation
