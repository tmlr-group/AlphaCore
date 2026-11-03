"Prepare user-supplied Parquet, JSONL, or JSON data with explicit column mapping."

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
        help="Hub repo id (owner/name), a local .parquet/.jsonl/.json file, "
        "or a directory holding one <split>.<ext> file per requested split.",
    )
    parser.add_argument(
        "--question-key",
        required=True,
        help="Column holding the problem statement; published as `statement`.",
    )
    parser.add_argument(
        "--answer-key",
        required=True,
        help="Column holding the gold answer; kept private. It must not also be "
        "passed to --question-key, --id-key, or --metadata-keys.",
    )
    parser.add_argument(
        "--id-key",
        help="Column holding a stable per-row id; published as `source_record_id`. "
        "Omitted, the row position within the split is used, which is only safe "
        "for a single-split build. Required when --splits names more than one split.",
    )
    parser.add_argument(
        "--metadata-keys",
        default="",
        help="Comma-separated columns copied verbatim into the private `extra` map "
        "(values must be JSON-serializable). Reusing a question/answer/id column is refused.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=api.default_root(),
        help="Root the build is written under; defaults to $ALPHAAPOLLO_DATA_DIR "
        "or ~/.alphaapollo/data_preprocess.",
    )
    parser.add_argument(
        "--dataset-name",
        required=True,
        help="Name the prepared build is stored and referenced under, e.g. geometry_drills. "
        "It is also the `source_id` hashed into every `task_uid`, and the output "
        "directory, so a default would let two unrelated builds collide on one path.",
    )
    parser.add_argument("--dataset-version", default="v1", help="Version directory under the name.")
    parser.add_argument(
        "--revision",
        help="Pin a Hub commit. Omitted, the current one is resolved and recorded. "
        "Refused for a local source, which is fingerprinted by content and has no "
        "commit to name.",
    )
    parser.add_argument(
        "--splits", default="train", help="Comma-separated split names to build, e.g. train,test."
    )
    parser.add_argument(
        "--format",
        choices=[item.value for item in api.OutputFormat],
        default="parquet",
        help="Output serialization format.",
    )
    parser.add_argument(
        "--if-exists",
        choices=[item.value for item in api.ExistingPolicy],
        default="reuse",
        help="What to do when the target build directory already exists.",
    )
    parser.add_argument(
        "--domain",
        default="custom",
        help="Public `domain` tag on every row, e.g. math or code.",
    )
    parser.add_argument(
        "--grader-id",
        default="exact_match",
        help="Private `grader_id` recorded for every row; names the grader an "
        "evaluation run should score these answers with.",
    )
    parser.add_argument(
        "--dataset-license",
        default="unverified",
        help="License recorded in the private provenance columns.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("prepare_custom_data")
    args = _parser(api, provider).parse_args(argv)
    prepared = provider.prepare(
        data_source=args.data_source,
        question_key=args.question_key,
        answer_key=args.answer_key,
        id_key=args.id_key,
        metadata_keys=tuple(key.strip() for key in args.metadata_keys.split(",") if key.strip()),
        output_root=args.output_root,
        dataset_name=args.dataset_name,
        dataset_version=args.dataset_version,
        revision=args.revision,
        splits=tuple(split.strip() for split in args.splits.split(",") if split.strip()),
        output_format=args.format,
        if_exists=args.if_exists,
        domain=args.domain,
        grader_id=args.grader_id,
        dataset_license=args.dataset_license,
    )
    print(prepared.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
