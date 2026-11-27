"Prepare the pinned 60-case RoboDojo layout panel in the shared dataset format."

from __future__ import annotations

import argparse
from pathlib import Path

from .data import preparation_provider


def _nonnegative_steps(value):
    steps = int(value)
    if steps < 0:
        raise argparse.ArgumentTypeError("extra episode steps must be nonnegative")
    return steps


def main(argv=None):
    _, provider = preparation_provider("robotics.prepare_robodojo")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-checkout", required=True)
    parser.add_argument("--eval-seed", type=int, choices=(0, 1, 2), default=0)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--dataset-name", default="robodojo_panel60")
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument("--output-format", choices=("parquet", "jsonl"), default="parquet")
    parser.add_argument("--memory", action="store_true", help="Four-task harness Memory comparison")
    parser.add_argument(
        "--extra-episode-steps",
        type=_nonnegative_steps,
        default=argparse.SUPPRESS,
        help="Explicit diagnostic steps added to each native task horizon (default: 0)",
    )
    args = parser.parse_args(argv)
    result = provider.prepare(**vars(args))
    print(result.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
