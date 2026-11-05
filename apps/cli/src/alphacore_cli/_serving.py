"""Load a versioned serving operation only after command parsing."""

from __future__ import annotations

import argparse
import importlib
from types import ModuleType


def provider(
    parser: argparse.ArgumentParser, module: str, *, legacy: str | None = None
) -> ModuleType:
    """Use the canonical owner; only a missing owner permits legacy fallback."""
    try:
        try:
            result = importlib.import_module(module)
        except ModuleNotFoundError as error:
            if legacy is None or (
                error.name != module and not module.startswith(str(error.name) + ".")
            ):
                raise
            result = importlib.import_module(legacy)
    except ImportError as error:
        parser.error(f"serving provider is unavailable: {error}")
    if getattr(result, "SERVING_API_VERSION", None) != 1:
        parser.error(f"{module} requires serving API version 1")
    return result
