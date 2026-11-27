"""Compatibility import for alphacore.model_content.answer_extraction."""

import sys
from typing import TYPE_CHECKING

from alphacore.model_content import answer_extraction as _implementation

if TYPE_CHECKING:
    from alphacore.model_content.answer_extraction import *  # noqa: F403

sys.modules[__name__] = _implementation
