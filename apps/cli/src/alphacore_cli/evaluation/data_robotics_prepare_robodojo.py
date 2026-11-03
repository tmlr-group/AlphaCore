'Prepare the pinned 60-case RoboDojo layout panel in the shared dataset format.'
from __future__ import annotations

import argparse
from pathlib import Path
from collections.abc import Sequence

from .data import preparation_provider

def main(argv=None):
    api, provider = preparation_provider('robotics.prepare_robodojo')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-checkout", required=True)
    parser.add_argument("--eval-seed", type=int, choices=(0, 1, 2), default=0)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--dataset-name", default="robodojo_panel60")
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument("--output-format", choices=("parquet", "jsonl"), default="parquet")
    parser.add_argument("--memory", action="store_true", help="Four-task harness Memory comparison")
    args = parser.parse_args(argv)
    result = provider.prepare(**vars(args))
    print(result.root)


if __name__ == "__main__":
    raise SystemExit(main())
