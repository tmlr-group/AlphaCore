# Copyright 2026 TMLR Group
# Licensed under the Apache License, Version 2.0.

"Regenerate harness task catalogs from explicit clean simulator checkouts."

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .data import preparation_provider


def main(argv: Sequence[str] | None = None) -> int:
    api, provider = preparation_provider("robotics.generate_libero_catalog")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", required=True, choices=("libero", "liberopro"))
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify an existing packaged catalog instead of replacing it",
    )
    args = parser.parse_args(argv)
    output = provider.build_catalog(
        args.benchmark, args.source_root, output=args.output, check=args.check
    )
    if output is not None:
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
