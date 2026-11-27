"""Compatibility import for alphacore.execution.working_directories.local_directory."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution.working_directories import local_directory as _implementation

if TYPE_CHECKING:
    from alphacore.execution.working_directories.local_directory import *  # noqa: F403

sys.modules[__name__] = _implementation
