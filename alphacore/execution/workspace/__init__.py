"""Compatibility imports for execution working directories."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution import working_directories as _implementation
from alphacore.execution.working_directories import lease as _lease
from alphacore.execution.working_directories import snapshot as _snapshot

# Keep old submodule imports bound to the same implementations.
sys.modules[f"{__name__}.lease"] = _lease
sys.modules[f"{__name__}.snapshot"] = _snapshot
if TYPE_CHECKING:
    from alphacore.execution.working_directories import *  # noqa: F403

sys.modules[__name__] = _implementation
