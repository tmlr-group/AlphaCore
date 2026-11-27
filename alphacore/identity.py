"""Compatibility import for alphacore.security.package_verification."""

import sys
from typing import TYPE_CHECKING

from alphacore.security import package_verification as _implementation

if TYPE_CHECKING:
    from alphacore.security.package_verification import *  # noqa: F403

sys.modules[__name__] = _implementation
