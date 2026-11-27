"""Compatibility import for alphacore.http_targets.object_store."""

import sys
from typing import TYPE_CHECKING

from alphacore.http_targets import object_store as _implementation

if TYPE_CHECKING:
    from alphacore.http_targets.object_store import *  # noqa: F403

sys.modules[__name__] = _implementation
