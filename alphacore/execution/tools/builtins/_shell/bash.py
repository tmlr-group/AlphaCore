"""Compatibility import for the public Bash tool module."""

import sys

from alphacore.execution.tools.builtins import bash as _implementation

sys.modules[__name__] = _implementation
