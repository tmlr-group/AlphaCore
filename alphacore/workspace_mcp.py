"""Compatibility import for alphacore.workspace_client.mcp_server."""

import sys
from typing import TYPE_CHECKING

from alphacore.workspace_client import mcp_server as _implementation

if TYPE_CHECKING:
    from alphacore.workspace_client.mcp_server import *  # noqa: F403

sys.modules[__name__] = _implementation
