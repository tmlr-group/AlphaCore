# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Prepare official RoboCasa target50 tasks without constructing simulator scenes.

Each row identifies one task. The evaluator owns the fifty reset ordinals;
the official Gym reset supplies each episode's sampled instruction.
Legacy fixed-scene snapshots must be regenerated, never relabeled."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .data import preparation_provider


def _parser(api, provider) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-source",
        help=(
            f"Local task catalog path. Omitted, the vendored {provider.SNAPSHOT_PATH.name} is used."
        ),
    )
    parser.add_argument(
        "--environment-version",
        required=True,
        help="The robocasa+robosuite checkout that generated the rows, as "
        "robocasa-<40-character sha>+robosuite-<40-character sha>; recorded in every "
        "private row and cross-checked against the catalog sidecar's source pins.",
    )
    parser.add_argument(
        "--suite",
        required=True,
        choices=sorted(provider.SUITES | {"all"}),
        help="One suite, or all suites for the canonical target50 evaluation.",
    )
    parser.add_argument(
        "--source-revision",
        required=True,
        help="Full 40-character commit SHA of the pinned robocasa checkout; must "
        "match the Profile's benchmark_revision and the catalog sidecar's "
        "source pin.",
    )
    parser.add_argument(
        "--dataset-license",
        default="unverified",
        help="License of the generated manifest; unverified unless evidence is recorded.",
    )
    parser.add_argument(
        "--original-content-owner",
        default="unverified",
        help="Owner of the upstream content the manifest derives from.",
    )
    parser.add_argument(
        "--original-content-license",
        default="unverified",
        help="License of the upstream content the manifest derives from.",
    )
    parser.add_argument("--scene-split", choices=("pretrain", "target"), default="pretrain")
    parser.add_argument(
        "--extra-episode-steps",
        type=int,
        default=0,
        help="Diagnostic extension of each official task horizon.",
    )
    parser.add_argument("--output-root", type=Path, default=api.default_root())
    parser.add_argument("--dataset-name", default=None)
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument("--splits", default="train")
    parser.add_argument(
        "--format", choices=[item.value for item in api.OutputFormat], default="parquet"
    )
    parser.add_argument(
        "--if-exists", choices=[item.value for item in api.ExistingPolicy], default="reuse"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("robotics.prepare_robocasa")
    args = _parser(api, provider).parse_args(argv)
    prepared = provider.prepare(
        environment_version=args.environment_version,
        suite=args.suite,
        scene_split=args.scene_split,
        extra_episode_steps=args.extra_episode_steps,
        source_revision=args.source_revision,
        dataset_license=args.dataset_license,
        original_content_owner=args.original_content_owner,
        original_content_license=args.original_content_license,
        dataset_name=args.dataset_name,
        data_source=args.data_source,
        output_root=args.output_root,
        dataset_version=args.dataset_version,
        splits=tuple(split.strip() for split in args.splits.split(",") if split.strip()),
        output_format=args.format,
        if_exists=args.if_exists,
    )
    print(prepared.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
