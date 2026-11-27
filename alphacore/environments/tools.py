"""Compatibility import for alphacore.environments.tool_environment."""

import sys
from typing import TYPE_CHECKING

from alphacore.environments import tool_environment as _implementation

if TYPE_CHECKING:
    from alphacore.environments.tool_environment import *  # noqa: F403

sys.modules[__name__] = _implementation
