"""Compatibility import for alphacore.generation.provider_grants."""

import sys
from typing import TYPE_CHECKING

from alphacore.generation import provider_grants as _implementation

if TYPE_CHECKING:
    from alphacore.generation.provider_grants import *  # noqa: F403

sys.modules[__name__] = _implementation
