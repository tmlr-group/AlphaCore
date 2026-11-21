"""Serve a RoboDojo policy with an explicit checkpoint identity output."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from ._serving import batch_arguments, provider

MODULE = "alphaapollo.domains.robotics.policy.serving.robodojo_server"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--identity-output", required=True, type=Path)
    parser.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1"])
    parser.add_argument("--port", type=int, default=18830)
    batch_arguments(parser)
    parser.add_argument("--server-id", default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    provider(parser, MODULE).serve(**vars(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
