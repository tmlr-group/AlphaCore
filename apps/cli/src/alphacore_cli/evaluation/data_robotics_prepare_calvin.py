"Prepare the official CALVIN LH-MTLC evaluation chains from pinned checkouts.\n\nThe formal sources are ``third_party/calvin`` and ``third_party/calvin_env`` at\nthe revisions recorded by the repository gitlinks. Preparation enumerates the\nofficial 1,000 chains through upstream ``get_sequences(1000)`` and emits one row\nper chain. It reads no ``.npz`` frames, downloads no corpus, and starts no\nsimulator: a chain's ``(robot_obs, scene_obs)`` is reconstructed at reset from\nits recorded symbolic initial condition, exactly as upstream does."
from __future__ import annotations

import argparse
from pathlib import Path
from collections.abc import Sequence

from .data import preparation_provider

def _parser(api, provider) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--environment-version",
        help=(
            "Runtime compatibility label recorded in prepared tasks; defaults to a "
            "label naming both the calvin and calvin_env pins."
        ),
    )
    parser.add_argument(
        "--num-sequences",
        type=int,
        default=provider.OFFICIAL_NUM_SEQUENCES,
        help=(
            "Official chain count; defaults to 1000. Any other value produces a "
            "different enumeration, not a prefix of the official one, so it is a "
            "diagnostic build rather than the benchmark."
        ),
    )
    parser.add_argument(
        "--dataset-name",
        help="Prepared Dataset name; defaults to the CALVIN LH-MTLC suite name.",
    )
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument(
        "--splits",
        help="Prepared split name; defaults to test.",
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
    api, provider = preparation_provider('robotics.prepare_calvin')
    parser = _parser(api, provider)
    args = parser.parse_args(argv)
    splits = (
        None
        if args.splits is None
        else tuple(split.strip() for split in args.splits.split(",") if split.strip())
    )
    if args.splits is not None and len(splits or ()) != 1:
        parser.error("CALVIN preparation accepts exactly one --splits value")
    prepared = provider.prepare(
        environment_version=args.environment_version,
        num_sequences=args.num_sequences,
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
