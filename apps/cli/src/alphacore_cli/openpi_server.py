"""Serve an explicitly identified OpenPI policy through Apollo's public operation."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Callable, Sequence

from ._serving import batch_arguments, provider

MODULE = "alphaapollo.domains.robotics.policy.serving.openpi.openpi_policy_server"


def parse_args(
    argv: Sequence[str] | None = None, *, validate: Callable[..., None] | None = None
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--checkpoint-identity", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--policy-seed",
        type=int,
        default=argparse.SUPPRESS,
        help="Initial JAX policy RNG seed; any inference advances it",
    )
    parser.add_argument(
        "--policy-rng-advance",
        type=int,
        default=argparse.SUPPRESS,
        help="Advance the policy RNG by N splits without inference; requires --policy-seed",
    )
    batch_arguments(parser)
    parser.add_argument("--benchmark", choices=("libero", "robocasa"), default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if validate is None:
        validate = provider(parser, MODULE).validate_serve_options
    try:
        validate(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    operation = provider(argparse.ArgumentParser(description=__doc__), MODULE)
    logging.basicConfig(level=logging.INFO, force=True)
    operation.serve(**vars(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
