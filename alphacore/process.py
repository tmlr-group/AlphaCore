"""Compatibility import for alphacore.execution.process_records."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution import process_records as _implementation

if TYPE_CHECKING:
    from alphacore.execution.process_records import *  # noqa: F403

sys.modules[__name__] = _implementation
