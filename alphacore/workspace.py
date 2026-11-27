"""Compatibility import for alphacore.workspace_client.http_client."""

import sys
from typing import TYPE_CHECKING

from alphacore.workspace_client import http_client as _implementation

if TYPE_CHECKING:
    from alphacore.workspace_client.http_client import *  # noqa: F403

sys.modules[__name__] = _implementation
