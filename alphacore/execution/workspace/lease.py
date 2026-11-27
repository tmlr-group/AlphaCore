"""Compatibility import for execution working-directory lease."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution.working_directories import lease as _implementation

if TYPE_CHECKING:
    from alphacore.execution.working_directories.lease import *  # noqa: F403

sys.modules[__name__] = _implementation
