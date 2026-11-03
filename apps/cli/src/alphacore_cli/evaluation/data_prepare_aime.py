"Prepare an AIME dataset from Hugging Face Hub or local tabular files."

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .data import preparation_provider


def _parser(api, provider) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-source",
        required=True,
        help="Hub repo id (owner/name) or a local .parquet/.jsonl/.json path.",
    )
    parser.add_argument(
        "--revision",
        help="Pin a Hub commit. Omitted, the current one is resolved and recorded. "
        "Refused for a local source, which has no commit to name.",
    )
    parser.add_argument("--output-root", type=Path, default=api.default_root())
    parser.add_argument(
        "--dataset-name",
        required=True,
        help="Name the prepared build is stored and referenced under, e.g. aime2026_30.",
    )
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument("--splits", default="train")
    parser.add_argument(
        "--format", choices=[item.value for item in api.OutputFormat], default="parquet"
    )
    parser.add_argument(
        "--if-exists", choices=[item.value for item in api.ExistingPolicy], default="reuse"
    )
    parser.add_argument("--dataset-license", default="CC-BY-NC-SA-4.0")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("prepare_aime")
    args = _parser(api, provider).parse_args(argv)
    prepared = provider.prepare(
        data_source=args.data_source,
        revision=args.revision,
        output_root=args.output_root,
        dataset_name=args.dataset_name,
        dataset_version=args.dataset_version,
        splits=tuple(split.strip() for split in args.splits.split(",") if split.strip()),
        output_format=args.format,
        if_exists=args.if_exists,
        dataset_license=args.dataset_license,
    )
    print(prepared.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
