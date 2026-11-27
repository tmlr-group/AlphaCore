"""Compatibility import for alphacore.execution.container_runtime.docker_program."""

import sys
from typing import TYPE_CHECKING

from alphacore.execution.container_runtime import docker_program as _implementation

if TYPE_CHECKING:
    from alphacore.execution.container_runtime.docker_program import *  # noqa: F403

sys.modules[__name__] = _implementation
