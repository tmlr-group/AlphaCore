"""Serve Apollo's SAM3 operation with explicit model and artifact locations."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from ._serving import provider

MODULE = "alphaapollo.domains.robotics.tools.serving.sam3"
LEGACY_MODULE = "alphaapollo.common.execution.tools.robotics.serving.sam3"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8003)
    parser.add_argument("--model-path", required=True)
    parser.add_argument("--artifact-root", required=True, type=Path)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args(argv)
    provider(parser, MODULE, legacy=LEGACY_MODULE).serve(**vars(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
