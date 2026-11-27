"""Compatibility import for alphacore.stable_json."""

import sys
from typing import TYPE_CHECKING

from alphacore import stable_json as _implementation

if TYPE_CHECKING:
    from alphacore.stable_json import *  # noqa: F403

sys.modules[__name__] = _implementation
