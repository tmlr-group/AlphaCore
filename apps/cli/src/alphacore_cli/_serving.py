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


def batch_arguments(parser):
    """Shared presentation for provider-owned VLA batching settings."""
    from pathlib import Path

    parser.add_argument("--max-batch", type=int, default=argparse.SUPPRESS)
    parser.add_argument("--window-ms", type=float, default=argparse.SUPPRESS)
    parser.add_argument("--max-pending", type=int, default=argparse.SUPPRESS)
    parser.add_argument("--request-timeout-s", type=float, default=argparse.SUPPRESS)
    parser.add_argument("--harness-port", type=int, default=argparse.SUPPRESS)
    parser.add_argument("--stats-output", type=Path, default=argparse.SUPPRESS)
    parser.add_argument("--rng-mode", choices=("connection", "episode"), default=argparse.SUPPRESS)
    parser.add_argument("--fixed-batch", action="store_true", default=argparse.SUPPRESS)
