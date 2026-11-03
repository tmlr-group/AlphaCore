# Copyright 2026 TMLR Group
# Licensed under the Apache License, Version 2.0.

'Prepare the pinned VLABench track-1 catalog without importing its simulator.'
from __future__ import annotations

import argparse
from pathlib import Path
from collections.abc import Sequence

from .data import preparation_provider

def main(argv=None):
    api, provider = preparation_provider('robotics.prepare_vlabench')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--output-root", type=Path, default=api.default_root())
    parser.add_argument(
        "--format", choices=[item.value for item in api.OutputFormat], default="parquet"
    )
    parser.add_argument(
        "--if-exists", choices=[item.value for item in api.ExistingPolicy], default="reuse"
    )
    args = parser.parse_args(argv)
    result = provider.prepare(
        source_root=args.source_root,
        output_root=args.output_root,
        output_format=args.format,
        if_exists=args.if_exists,
    )
    print(result.root)


if __name__ == "__main__":
    raise SystemExit(main())
