"""Compatibility import for alphacore.http_targets.event_delivery."""

import sys
from typing import TYPE_CHECKING

from alphacore.http_targets import event_delivery as _implementation

if TYPE_CHECKING:
    from alphacore.http_targets.event_delivery import *  # noqa: F403

sys.modules[__name__] = _implementation
