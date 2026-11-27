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

"""Export the official target50 task catalog without importing any simulator.

This CLI replaces fixed-scene snapshot generation. No layouts, object pools,
instructions, seeds, or reset states are frozen into its output."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .data import preparation_provider


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("robotics.generate_robocasa_snapshot")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=None)
    parser.add_argument(
        "--source-revision",
        choices=sorted(provider.SUPPORTED_ROBOCASA_REVISIONS),
        default=provider.ROBOCASA_REVISION,
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", type=Path, metavar="CATALOG")
    args = parser.parse_args(argv)
    output = provider.build_catalog(
        source_root=args.source_root,
        source_revision=args.source_revision,
        output=args.output,
        check=args.check,
    )
    if output is not None:
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
