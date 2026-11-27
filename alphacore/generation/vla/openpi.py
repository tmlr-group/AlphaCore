"""Compatibility import for alphacore.generation.vla.openpi_client."""

import sys
from typing import TYPE_CHECKING

from alphacore.generation.vla import openpi_client as _implementation

if TYPE_CHECKING:
    from alphacore.generation.vla.openpi_client import *  # noqa: F403

sys.modules[__name__] = _implementation
