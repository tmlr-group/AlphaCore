"""Compatibility import for execution working-directory snapshot."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution.working_directories import snapshot as _implementation

if TYPE_CHECKING:
    from alphacore.execution.working_directories.snapshot import *  # noqa: F403

sys.modules[__name__] = _implementation
