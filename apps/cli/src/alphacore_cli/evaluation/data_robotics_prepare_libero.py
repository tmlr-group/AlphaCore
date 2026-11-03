"""Prepare canonical LIBERO task metadata from the packaged harness catalog.

The catalog was generated from the simulator revision pinned by the harness
image. Preparation needs no simulator checkout or import and emits one immutable
row per Task. Episode ordinals select Initial States at evaluation time."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .data import preparation_provider


def _parser(api, provider) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True, choices=provider.LIBERO_SUITES)
    parser.add_argument(
        "--environment-version",
        help=(
            "Optional migration assertion; must equal the version derived from the "
            "pinned LIBERO revision."
        ),
    )
    parser.add_argument(
        "--dataset-name",
        help="Prepared Dataset name; defaults to the selected LIBERO suite.",
    )
    parser.add_argument("--dataset-version", default="v2")
    parser.add_argument(
        "--task-order-index",
        type=int,
        default=0,
        help="Official LIBERO task-order index; defaults to 0.",
    )
    parser.add_argument(
        "--splits",
        help="Prepared split name; defaults to train for libero_90 and test otherwise.",
    )
    parser.add_argument("--output-root", type=Path, default=api.default_root())
    parser.add_argument(
        "--format", choices=[item.value for item in api.OutputFormat], default="parquet"
    )
    parser.add_argument(
        "--if-exists", choices=[item.value for item in api.ExistingPolicy], default="reuse"
    )
    parser.add_argument("--dataset-license", default="unverified")
    parser.add_argument("--original-content-owner", default="unverified")
    parser.add_argument("--original-content-license", default="unverified")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("robotics.prepare_libero")
    parser = _parser(api, provider)
    args = parser.parse_args(argv)
    splits = (
        None
        if args.splits is None
        else tuple(split.strip() for split in args.splits.split(",") if split.strip())
    )
    if args.splits is not None and len(splits or ()) != 1:
        parser.error("LIBERO preparation accepts exactly one --splits value")
    prepared = provider.prepare(
        suite=args.suite,
        environment_version=args.environment_version,
        task_order_index=args.task_order_index,
        dataset_name=args.dataset_name,
        dataset_version=args.dataset_version,
        split=(splits or (None,))[0],
        output_root=args.output_root,
        output_format=args.format,
        if_exists=args.if_exists,
        dataset_license=args.dataset_license,
        original_content_owner=args.original_content_owner,
        original_content_license=args.original_content_license,
    )
    print(prepared.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
