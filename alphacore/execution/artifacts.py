"""Compatibility import for alphacore.execution.artifact_writer."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution import artifact_writer as _implementation

if TYPE_CHECKING:
    from alphacore.execution.artifact_writer import *  # noqa: F403

sys.modules[__name__] = _implementation
