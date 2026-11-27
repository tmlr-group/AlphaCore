"""Compatibility import for alphacore.model_content.content_limits."""

import sys
from typing import TYPE_CHECKING

from alphacore.model_content import content_limits as _implementation

if TYPE_CHECKING:
    from alphacore.model_content.content_limits import *  # noqa: F403

sys.modules[__name__] = _implementation
