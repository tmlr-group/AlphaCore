"""Prepare harness-backed LIBERO-Pro rows from pinned published assets.

Task order comes from AlphaApollo's verified packaged catalog. Task inputs come
from one immutable Hugging Face revision. Preparation never imports a simulator
checkout or generates assets while preparing or scoring."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .data import preparation_provider


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("robotics.prepare_liberopro")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--suite", choices=provider.LIBEROPRO_SUITES)
    mode.add_argument(
        "--prepare-assets",
        action="store_true",
        help="verify downloaded cells and create their input manifest and offline tree metadata",
    )
    parser.add_argument("--output-root", type=Path, default=api.default_root())
    parser.add_argument("--dataset-version", default="v2")
    parser.add_argument(
        "--format", choices=[item.value for item in api.OutputFormat], default="parquet"
    )
    args = parser.parse_args(argv)
    if args.prepare_assets:
        print(provider.prepare_assets(asset_root=args.asset_root))
        return 0
    print(
        provider.prepare(
            asset_root=args.asset_root,
            suite=args.suite,
            output_root=args.output_root,
            output_format=args.format,
            dataset_version=args.dataset_version,
        ).root
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
