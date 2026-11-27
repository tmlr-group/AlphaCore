"""Compatibility import for alphacore.security.accounts_and_permissions."""

import sys
from typing import TYPE_CHECKING

from alphacore.security import accounts_and_permissions as _implementation

if TYPE_CHECKING:
    from alphacore.security.accounts_and_permissions import *  # noqa: F403

sys.modules[__name__] = _implementation
