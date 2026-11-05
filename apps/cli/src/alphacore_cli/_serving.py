"""Load a versioned serving operation only after command parsing."""

from __future__ import annotations

import argparse
import importlib
from types import ModuleType


def provider(parser: argparse.ArgumentParser, module: str) -> ModuleType:
    """Require the canonical owner from the coordinated package combination."""
    try:
        result = importlib.import_module(module)
    except ImportError as error:
        parser.error(f"serving provider is unavailable: {error}")
    if getattr(result, "SERVING_API_VERSION", None) != 1:
        parser.error(f"{module} requires serving API version 1")
    return result
